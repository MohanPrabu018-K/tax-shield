"""RBAC, Multi-Tenancy, Governance, and Enterprise Configuration API.

Mounts under `/api/rbac/*`.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request

from app.audit import log_event
from app.auth import get_current_active_user, get_password_hash
from app.config import settings
from app.database import get_database
from app.models import User
from app.rbac import (
    CANONICAL_ROLES,
    DEFAULT_TEMPLATES,
    FIRM_WIDE_ROLES,
    PRIVILEGED_MFA_ROLES,
    ROLE_ALIASES,
    ROLE_METADATA,
    ROLE_PERMISSIONS,
    TenantContext,
    get_tenant_context,
    normalize_role,
    record_access_log,
    require_permission,
    resolve_permissions,
)
from app.validation import parse_object_id

router = APIRouter(prefix="/api/rbac", tags=["RBAC & Governance"])

_FALLBACK_SEAT_LIMITS: dict[str, int] = {
    "free": 1,
    "starter": 3,
    "business": 15,
    "pro": 15,
    "professional": 15,
    "ca": 100,
    "enterprise": 100,
}

_ENTERPRISE_FEATURES = {"multi_branch", "white_label", "public_api", "webhooks"}


def _rid(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


def _serialize(doc: Any) -> Any:
    if isinstance(doc, list):
        return [_serialize(x) for x in doc]
    if isinstance(doc, dict):
        out: dict[str, Any] = {}
        for k, v in doc.items():
            if isinstance(v, ObjectId):
                v = str(v)
            elif isinstance(v, datetime):
                v = v.isoformat()
            elif isinstance(v, (list, dict)):
                v = _serialize(v)
            out[k] = v
        if "_id" in doc and "id" not in out:
            out["id"] = str(doc["_id"])
        return out
    if isinstance(doc, ObjectId):
        return str(doc)
    if isinstance(doc, datetime):
        return doc.isoformat()
    return doc


async def _effective_plan_and_limits(db, ctx: TenantContext, user_id: Any) -> tuple[str, int, set[str]]:
    """Resolve effective plan id, seat limit, and entitled features for the org."""
    from app import commerce as C

    org = await db.organizations.find_one({"_id": ctx.organization_id})
    sub = await db.subscriptions.find_one({"organization_id": ctx.organization_id})
    if sub is None:
        sub = await db.subscriptions.find_one({"user_id": user_id})

    now = datetime.utcnow()
    plan_id = (org or {}).get("plan") or ctx.plan or "free"
    if sub:
        status = sub.get("status", "ACTIVE")
        if status in ("CANCELLED", "EXPIRED", "SUSPENDED"):
            plan_id = "free"
        elif status == "TRIAL" and sub.get("trial_ends_at"):
            try:
                if now > sub["trial_ends_at"]:
                    plan_id = "free"
                else:
                    plan_id = sub.get("plan", plan_id)
            except Exception:
                plan_id = sub.get("plan", plan_id)
        else:
            sub_plan = sub.get("plan", "free")
            # If org has an explicit higher plan set directly, respect it when sub is default free
            if sub_plan != "free" or plan_id == "free":
                plan_id = sub_plan

    # 14-day practice evaluation window on newly auto-provisioned free orgs
    effective_eval = plan_id
    trial_ends = (org or {}).get("trial_ends_at") or ctx.trial_ends_at
    if plan_id == "free" and trial_ends is not None:
        try:
            if now <= trial_ends and (not sub or sub.get("status") not in ("CANCELLED", "EXPIRED", "SUSPENDED")):
                effective_eval = "professional"
        except Exception:
            pass

    plan_def = C.PLANS.get(effective_eval) or C.PLANS.get(plan_id) or {}
    seat_limit = (
        (plan_def.get("limits") or {}).get("seats")
        or _FALLBACK_SEAT_LIMITS.get(effective_eval)
        or _FALLBACK_SEAT_LIMITS.get(plan_id)
        or 1
    )
    features = set(plan_def.get("features") or [])
    if effective_eval in ("enterprise", "ca"):
        features |= _ENTERPRISE_FEATURES
    return effective_eval, int(seat_limit), features


async def _require_enterprise_feature(db, ctx: TenantContext, user_id: Any, feature: str) -> str:
    plan_id, _, features = await _effective_plan_and_limits(db, ctx, user_id)
    if feature not in features:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "feature_not_entitled",
                "feature": feature,
                "plan": plan_id,
                "message": f"Your {plan_id} plan does not include '{feature}'. Upgrade to Enterprise to unlock.",
            },
        )
    return plan_id


# ---------------------------------------------------------------------------
# 1. Context & Role Catalog
# ---------------------------------------------------------------------------

@router.get("/me")
async def get_rbac_me(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(get_tenant_context),
):
    db = await get_database()
    plan_id, seat_limit, features = await _effective_plan_and_limits(db, ctx, current_user.id)
    return {
        "user_id": ctx.user_id_str,
        "email": current_user.email,
        "name": current_user.name,
        "organization_id": ctx.organization_id_str,
        "organization_name": ctx.organization_name,
        "plan": plan_id,
        "seat_limit": seat_limit,
        "entitled_features": sorted(features),
        "trial_ends_at": ctx.trial_ends_at.isoformat() if ctx.trial_ends_at else None,
        "role": ctx.role,
        "role_label": ROLE_METADATA.get(ctx.role, {}).get("label", ctx.role),
        "is_firm_wide": ctx.is_firm_wide(),
        "branch_id": ctx.branch_id,
        "assigned_client_ids": ctx.assigned_client_ids,
        "assigned_engagement_ids": ctx.assigned_engagement_ids,
        "client_user_client_id": ctx.client_user_client_id,
        "permissions": sorted(ctx.permissions),
        "mfa_enabled": ctx.mfa_enabled,
        "mfa_recommended": ctx.mfa_recommended,
        "mfa_prioritized_role": ctx.role in PRIVILEGED_MFA_ROLES,
        "require_mfa_for_privileged_roles": ctx.require_mfa_for_privileged_roles,
        "privileged_mfa_roles": sorted(PRIVILEGED_MFA_ROLES),
    }


@router.get("/roles")
async def list_roles_and_templates(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(get_tenant_context),
):
    roles = []
    for role in CANONICAL_ROLES:
        meta = ROLE_METADATA[role]
        roles.append(
            {
                "role": role,
                "label": meta["label"],
                "description": meta["description"],
                "is_firm_wide": meta["is_firm_wide"],
                "mfa_prioritized": role in PRIVILEGED_MFA_ROLES,
                "permissions": sorted(ROLE_PERMISSIONS[role]),
            }
        )
    return {
        "roles": roles,
        "aliases": ROLE_ALIASES,
        "templates": DEFAULT_TEMPLATES,
        "privileged_mfa_roles": sorted(PRIVILEGED_MFA_ROLES),
    }


# ---------------------------------------------------------------------------
# 2. Organization MFA Policy
# ---------------------------------------------------------------------------

@router.get("/policy")
async def get_security_policy(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(get_tenant_context),
):
    db = await get_database()
    members = await db.memberships.find({"organization_id": ctx.organization_id, "active": {"$ne": False}}).to_list(None)
    user_ids = [m["user_id"] for m in members if m.get("user_id")]
    users_by_id: dict[str, dict] = {}
    if user_ids:
        for u in await db.users.find({"_id": {"$in": user_ids}}).to_list(None):
            users_by_id[str(u["_id"])] = u

    privileged_total = 0
    privileged_mfa_enabled = 0
    total_mfa_enabled = 0
    for m in members:
        role = normalize_role(m.get("role"))
        u = users_by_id.get(str(m.get("user_id")), {})
        mfa_on = bool(u.get("mfa_enabled", False))
        if mfa_on:
            total_mfa_enabled += 1
        if role in PRIVILEGED_MFA_ROLES:
            privileged_total += 1
            if mfa_on:
                privileged_mfa_enabled += 1

    return {
        "organization_id": ctx.organization_id_str,
        "require_mfa_for_privileged_roles": ctx.require_mfa_for_privileged_roles,
        "privileged_mfa_roles": sorted(PRIVILEGED_MFA_ROLES),
        "coverage": {
            "total_members": len(members),
            "total_mfa_enabled": total_mfa_enabled,
            "privileged_members": privileged_total,
            "privileged_mfa_enabled": privileged_mfa_enabled,
        },
    }


@router.put("/policy")
async def update_security_policy(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    require_mfa = bool(body.get("require_mfa_for_privileged_roles", False))
    await db.organizations.update_one(
        {"_id": ctx.organization_id},
        {"$set": {"require_mfa_for_privileged_roles": require_mfa, "updated_at": datetime.utcnow()}},
    )
    await log_event(
        "MFA_POLICY_UPDATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        meta={"require_mfa_for_privileged_roles": require_mfa},
        request_id=_rid(request),
    )
    return {
        "organization_id": ctx.organization_id_str,
        "require_mfa_for_privileged_roles": require_mfa,
    }


# ---------------------------------------------------------------------------
# 3. Members & Role Management
# ---------------------------------------------------------------------------

@router.get("/members")
async def list_members(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    memberships = await db.memberships.find({"organization_id": ctx.organization_id}).sort("created_at", 1).to_list(None)
    user_ids = [m["user_id"] for m in memberships if m.get("user_id")]
    users_by_id: dict[str, dict] = {}
    if user_ids:
        for u in await db.users.find({"_id": {"$in": user_ids}}).to_list(None):
            users_by_id[str(u["_id"])] = u

    out = []
    for m in memberships:
        uid_str = str(m.get("user_id"))
        u = users_by_id.get(uid_str, {})
        role = normalize_role(m.get("role"))
        mfa_enabled = bool(u.get("mfa_enabled", False))
        perms = sorted(
            resolve_permissions(
                role,
                permission_template=m.get("permission_template"),
                custom_permissions=m.get("custom_permissions"),
            )
        )
        out.append(
            {
                "id": str(m["_id"]),
                "organization_id": str(m["organization_id"]),
                "user_id": uid_str,
                "email": u.get("email", ""),
                "name": u.get("name", ""),
                "role": role,
                "role_label": ROLE_METADATA.get(role, {}).get("label", role),
                "is_firm_wide": role in FIRM_WIDE_ROLES,
                "branch_id": m.get("branch_id"),
                "permission_template": m.get("permission_template") or role,
                "custom_permissions": m.get("custom_permissions") or [],
                "permissions": perms,
                "active": m.get("active", True) is not False,
                "is_active_user": bool(u.get("is_active", True)),
                "mfa_enabled": mfa_enabled,
                "mfa_recommended": role in PRIVILEGED_MFA_ROLES and not mfa_enabled,
                "created_at": m["created_at"].isoformat() if isinstance(m.get("created_at"), datetime) else m.get("created_at"),
            }
        )
    return {"members": out, "total": len(out)}


@router.post("/members")
async def add_member(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac", require_mfa_if_policy=True)),
):
    email = (body.get("email") or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=422, detail="Valid member email is required")

    try:
        role = normalize_role(body.get("role"), strict=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    template = body.get("permission_template") or role
    if template and template not in DEFAULT_TEMPLATES:
        raise HTTPException(status_code=422, detail=f"Unknown permission template '{template}'")

    custom_perms = body.get("custom_permissions") or []
    branch_id = body.get("branch_id")
    now = datetime.utcnow()

    db = await get_database()
    plan_id, seat_limit, _ = await _effective_plan_and_limits(db, ctx, current_user.id)
    active_seats = await db.memberships.count_documents(
        {"organization_id": ctx.organization_id, "active": {"$ne": False}}
    )
    if active_seats >= seat_limit:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "plan_limit_reached",
                "limit": "seats",
                "plan": plan_id,
                "message": f"Your {plan_id} plan allows up to {seat_limit} team seats. Upgrade to add more members.",
            },
        )

    user_doc = await db.users.find_one({"email": email})
    created_user = False
    if user_doc is None:
        raw_pw = body.get("password")
        if raw_pw is not None and len(str(raw_pw)) < settings.MIN_PASSWORD_LEN:
            raise HTTPException(
                status_code=422,
                detail=f"Password must be at least {settings.MIN_PASSWORD_LEN} characters",
            )
        password_to_hash = str(raw_pw) if raw_pw else secrets.token_urlsafe(16)
        name = (body.get("name") or email.split("@")[0]).strip()
        new_user = {
            "email": email,
            "name": name,
            "hashed_password": get_password_hash(password_to_hash),
            "is_active": True,
            "token_version": 0,
            "is_admin": False,
            "mfa_enabled": False,
            "role": role,
            "organization_id": str(ctx.organization_id),
            "branch_id": branch_id,
            "tax_jurisdiction": "India",
            "financial_year": "2024-25",
            "risk_preference": "moderate",
            "created_at": now,
            "updated_at": now,
        }
        res_u = await db.users.insert_one(new_user)
        user_id = res_u.inserted_id
        user_doc = {**new_user, "_id": user_id}
        created_user = True
    else:
        user_id = user_doc["_id"]

    existing_mem = await db.memberships.find_one({"organization_id": ctx.organization_id, "user_id": user_id})
    if existing_mem is not None:
        raise HTTPException(status_code=409, detail="User is already a member of this organization")

    mem_doc = {
        "organization_id": ctx.organization_id,
        "user_id": user_id,
        "role": role,
        "branch_id": branch_id,
        "permission_template": template,
        "custom_permissions": list(custom_perms),
        "active": True,
        "invited_by": current_user.id,
        "created_at": now,
        "updated_at": now,
    }
    res_m = await db.memberships.insert_one(mem_doc)
    mem_doc["_id"] = res_m.inserted_id

    # Optional initial client assignments
    client_ids = body.get("client_ids") or []
    assigned_clients: list[str] = []
    for cid in client_ids:
        cid_str = str(cid)
        if not ObjectId.is_valid(cid_str):
            continue
        client_doc = await db.clients.find_one(
            {
                "_id": ObjectId(cid_str),
                "$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}],
            }
        )
        if client_doc:
            await db.client_assignments.update_one(
                {"organization_id": ctx.organization_id, "client_id": cid_str, "user_id": user_id},
                {
                    "$set": {
                        "organization_id": ctx.organization_id,
                        "client_id": cid_str,
                        "user_id": user_id,
                        "assigned_by": current_user.id,
                        "created_at": now,
                    }
                },
                upsert=True,
            )
            assigned_clients.append(cid_str)

    await log_event(
        "ROLE_CHANGED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"membership:{res_m.inserted_id}",
        meta={"target_user_id": str(user_id), "email": email, "role": role, "created_user": created_user},
        request_id=_rid(request),
    )

    return {
        "id": str(res_m.inserted_id),
        "user_id": str(user_id),
        "email": email,
        "name": user_doc.get("name", ""),
        "role": role,
        "permission_template": template,
        "branch_id": branch_id,
        "active": True,
        "created_user": created_user,
        "assigned_client_ids": assigned_clients,
    }


@router.patch("/members/{member_id}")
async def update_member(
    member_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac", require_mfa_if_policy=True)),
):
    db = await get_database()
    oid = parse_object_id(member_id, "member")
    mem = await db.memberships.find_one({"_id": oid, "organization_id": ctx.organization_id})
    if not mem:
        raise HTTPException(status_code=404, detail="Member not found")

    patch: dict[str, Any] = {"updated_at": datetime.utcnow()}
    old_role = normalize_role(mem.get("role"))
    new_role = old_role

    if "role" in body and body["role"] is not None:
        try:
            new_role = normalize_role(body["role"], strict=True)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        patch["role"] = new_role

    if "permission_template" in body and body["permission_template"] is not None:
        tmpl = body["permission_template"]
        if tmpl not in DEFAULT_TEMPLATES:
            raise HTTPException(status_code=422, detail=f"Unknown permission template '{tmpl}'")
        patch["permission_template"] = tmpl
    elif "role" in patch:
        patch["permission_template"] = new_role

    if "custom_permissions" in body and body["custom_permissions"] is not None:
        patch["custom_permissions"] = list(body["custom_permissions"])

    if "branch_id" in body:
        patch["branch_id"] = body["branch_id"]

    if "active" in body and body["active"] is not None:
        patch["active"] = bool(body["active"])

    # Prevent demoting or deactivating the last active firm_owner
    demoting_owner = old_role == "firm_owner" and (
        patch.get("role", "firm_owner") != "firm_owner" or patch.get("active", True) is False
    )
    if demoting_owner:
        other_owners = await db.memberships.count_documents(
            {
                "organization_id": ctx.organization_id,
                "_id": {"$ne": oid},
                "role": {"$in": ["firm_owner", "owner"]},
                "active": {"$ne": False},
            }
        )
        if other_owners == 0:
            raise HTTPException(status_code=422, detail="Cannot demote or deactivate the last active firm_owner")

    await db.memberships.update_one({"_id": oid}, {"$set": patch})
    if "role" in patch:
        await db.users.update_one({"_id": mem["user_id"]}, {"$set": {"role": new_role, "updated_at": datetime.utcnow()}})

    await log_event(
        "ROLE_CHANGED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"membership:{member_id}",
        meta={"old_role": old_role, "new_role": new_role, "patch": {k: v for k, v in patch.items() if k != "updated_at"}},
        request_id=_rid(request),
    )
    if "branch_id" in body:
        await log_event(
            "BRANCH_ASSIGNED",
            user_id=current_user.id,
            organization_id=ctx.organization_id,
            obj=f"membership:{member_id}",
            meta={"branch_id": body.get("branch_id")},
            request_id=_rid(request),
        )

    updated = await db.memberships.find_one({"_id": oid})
    return _serialize(updated)


# ---------------------------------------------------------------------------
# 4. Client & Engagement Assignments
# ---------------------------------------------------------------------------

@router.get("/client-assignments")
async def list_client_assignments(
    client_id: Optional[str] = None,
    user_id: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    q: dict[str, Any] = {"organization_id": ctx.organization_id}
    if client_id:
        q["client_id"] = str(client_id)
    if user_id and ObjectId.is_valid(user_id):
        q["user_id"] = ObjectId(user_id)

    rows = await db.client_assignments.find(q).sort("created_at", -1).to_list(None)
    return {"assignments": _serialize(rows)}


@router.post("/client-assignments")
async def create_client_assignment(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    client_id = str(body.get("client_id") or "").strip()
    target_user_raw = str(body.get("user_id") or "").strip()
    if not client_id or not target_user_raw:
        raise HTTPException(status_code=422, detail="client_id and user_id are required")

    target_uid = parse_object_id(target_user_raw, "user")
    client_oid = parse_object_id(client_id, "client")

    db = await get_database()
    client_doc = await db.clients.find_one({"_id": client_oid})
    if not client_doc:
        raise HTTPException(status_code=404, detail="Client not found")
    if client_doc.get("organization_id") and str(client_doc["organization_id"]) != ctx.organization_id_str:
        raise HTTPException(status_code=403, detail="Client belongs to another organization")

    member = await db.memberships.find_one({"organization_id": ctx.organization_id, "user_id": target_uid})
    if not member:
        raise HTTPException(status_code=404, detail="User is not a member of this organization")

    now = datetime.utcnow()
    role_override = body.get("role_override")
    if role_override:
        try:
            role_override = normalize_role(role_override, strict=True)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    await db.client_assignments.update_one(
        {"organization_id": ctx.organization_id, "client_id": str(client_oid), "user_id": target_uid},
        {
            "$set": {
                "organization_id": ctx.organization_id,
                "client_id": str(client_oid),
                "user_id": target_uid,
                "role_override": role_override,
                "assigned_by": current_user.id,
                "created_at": now,
            }
        },
        upsert=True,
    )
    saved = await db.client_assignments.find_one(
        {"organization_id": ctx.organization_id, "client_id": str(client_oid), "user_id": target_uid}
    )

    # If assigning a portal client user, also link clients.client_user_id for portal resolution
    if normalize_role(member.get("role")) == "client":
        await db.clients.update_one({"_id": client_oid}, {"$set": {"client_user_id": target_uid}})

    await log_event(
        "CLIENT_ASSIGNED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"client:{client_oid}",
        meta={"assigned_user_id": str(target_uid), "role_override": role_override},
        request_id=_rid(request),
    )
    return _serialize(saved)


@router.delete("/client-assignments/{assignment_id}")
async def delete_client_assignment(
    assignment_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    oid = parse_object_id(assignment_id, "client_assignment")
    existing = await db.client_assignments.find_one({"_id": oid, "organization_id": ctx.organization_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Client assignment not found")
    await db.client_assignments.delete_one({"_id": oid, "organization_id": ctx.organization_id})
    await log_event(
        "CLIENT_UNASSIGNED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"client:{existing.get('client_id')}",
        meta={"removed_user_id": str(existing.get("user_id"))},
        request_id=_rid(request),
    )
    return {"deleted": True, "id": assignment_id}


@router.get("/engagement-assignments")
async def list_engagement_assignments(
    engagement_id: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    q: dict[str, Any] = {"organization_id": ctx.organization_id}
    if engagement_id:
        q["engagement_id"] = str(engagement_id)
    rows = await db.engagement_assignments.find(q).sort("created_at", -1).to_list(None)
    return {"assignments": _serialize(rows)}


@router.post("/engagement-assignments")
async def create_engagement_assignment(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    engagement_id = str(body.get("engagement_id") or "").strip()
    target_user_raw = str(body.get("user_id") or "").strip()
    if not engagement_id or not target_user_raw:
        raise HTTPException(status_code=422, detail="engagement_id and user_id are required")

    target_uid = parse_object_id(target_user_raw, "user")
    eng_oid = parse_object_id(engagement_id, "engagement")

    db = await get_database()
    eng = await db.engagements.find_one({"_id": eng_oid})
    if not eng:
        raise HTTPException(status_code=404, detail="Engagement not found")
    if eng.get("organization_id") and str(eng["organization_id"]) != ctx.organization_id_str:
        raise HTTPException(status_code=403, detail="Engagement belongs to another organization")

    member = await db.memberships.find_one({"organization_id": ctx.organization_id, "user_id": target_uid})
    if not member:
        raise HTTPException(status_code=404, detail="User is not a member of this organization")

    now = datetime.utcnow()
    client_id = str(body.get("client_id") or eng.get("client_id") or "")
    can_approve = bool(body.get("can_approve", False))
    await db.engagement_assignments.update_one(
        {"organization_id": ctx.organization_id, "engagement_id": str(eng_oid), "user_id": target_uid},
        {
            "$set": {
                "organization_id": ctx.organization_id,
                "engagement_id": str(eng_oid),
                "client_id": client_id,
                "user_id": target_uid,
                "can_approve": can_approve,
                "assigned_by": current_user.id,
                "created_at": now,
            }
        },
        upsert=True,
    )
    saved = await db.engagement_assignments.find_one(
        {"organization_id": ctx.organization_id, "engagement_id": str(eng_oid), "user_id": target_uid}
    )
    await log_event(
        "ENGAGEMENT_ASSIGNED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"engagement:{eng_oid}",
        meta={"assigned_user_id": str(target_uid), "can_approve": can_approve},
        request_id=_rid(request),
    )
    return _serialize(saved)


@router.delete("/engagement-assignments/{assignment_id}")
async def delete_engagement_assignment(
    assignment_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    oid = parse_object_id(assignment_id, "engagement_assignment")
    existing = await db.engagement_assignments.find_one({"_id": oid, "organization_id": ctx.organization_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Engagement assignment not found")
    await db.engagement_assignments.delete_one({"_id": oid, "organization_id": ctx.organization_id})
    await log_event(
        "ENGAGEMENT_UNASSIGNED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"engagement:{existing.get('engagement_id')}",
        meta={"removed_user_id": str(existing.get("user_id"))},
        request_id=_rid(request),
    )
    return {"deleted": True, "id": assignment_id}


# ---------------------------------------------------------------------------
# 5. Security Access Logs
# ---------------------------------------------------------------------------

@router.get("/access-logs")
async def list_access_logs(
    event: Optional[str] = None,
    limit: int = 50,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    capped_limit = max(1, min(limit, 200))
    q: dict[str, Any] = {"organization_id": ctx.organization_id}
    if event:
        q["event"] = event.strip().upper()
    rows = await db.access_logs.find(q).sort("created_at", -1).to_list(capped_limit)
    return {"logs": _serialize(rows), "total": len(rows)}


# ---------------------------------------------------------------------------
# 6. Branch-Ready Architecture & Enterprise Features
# ---------------------------------------------------------------------------

@router.get("/branches")
async def list_branches(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_branches")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "multi_branch")
    rows = await db.branches.find({"organization_id": ctx.organization_id}).sort("name", 1).to_list(None)
    return {"branches": _serialize(rows)}


@router.post("/branches")
async def create_branch(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_branches")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "multi_branch")

    name = (body.get("name") or "").strip()
    code = (body.get("code") or "").strip().upper()
    if not name or not code:
        raise HTTPException(status_code=422, detail="Branch name and code are required")

    dup = await db.branches.find_one({"organization_id": ctx.organization_id, "code": code})
    if dup:
        raise HTTPException(status_code=409, detail=f"Branch code '{code}' already exists")

    doc_in = {
        "organization_id": ctx.organization_id,
        "name": name,
        "code": code,
        "city": (body.get("city") or "").strip(),
        "state": (body.get("state") or "").strip(),
        "is_head_office": bool(body.get("is_head_office", False)),
        "active": True,
        "created_by": current_user.id,
        "created_at": datetime.utcnow(),
    }
    res = await db.branches.insert_one(doc_in)
    doc_in["_id"] = res.inserted_id
    await log_event(
        "BRANCH_CREATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"branch:{res.inserted_id}",
        meta={"code": code, "name": name},
        request_id=_rid(request),
    )
    return _serialize(doc_in)


@router.get("/white-label")
async def get_white_label(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "white_label")
    org = await db.organizations.find_one({"_id": ctx.organization_id})
    return {"white_label": (org or {}).get("white_label") or {}}


@router.put("/white-label")
async def update_white_label(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "white_label")
    wl = {
        "brand_name": (body.get("brand_name") or "").strip(),
        "logo_url": (body.get("logo_url") or "").strip(),
        "primary_color": (body.get("primary_color") or "#1d4ed8").strip(),
        "custom_domain": (body.get("custom_domain") or "").strip(),
    }
    await db.organizations.update_one(
        {"_id": ctx.organization_id},
        {"$set": {"white_label": wl, "updated_at": datetime.utcnow()}},
    )
    await log_event(
        "WHITE_LABEL_UPDATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        meta={"brand_name": wl["brand_name"]},
        request_id=_rid(request),
    )
    return {"white_label": wl}


@router.get("/api-keys")
async def list_api_keys(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "public_api")
    rows = await db.api_keys.find({"organization_id": ctx.organization_id}).sort("created_at", -1).to_list(None)
    sanitized = [
        {k: v for k, v in _serialize(r).items() if k != "key_hash"}
        for r in rows
    ]
    return {"api_keys": sanitized}


@router.post("/api-keys")
async def create_api_key(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "public_api")
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="API key name is required")
    scopes = list(body.get("scopes") or ["clients:read"])
    raw_key = f"ts_live_{secrets.token_urlsafe(24)}"
    key_prefix = raw_key[:14]
    key_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    doc_in = {
        "organization_id": ctx.organization_id,
        "name": name,
        "key_prefix": key_prefix,
        "key_hash": key_hash,
        "scopes": scopes,
        "active": True,
        "created_by": current_user.id,
        "created_at": datetime.utcnow(),
    }
    res = await db.api_keys.insert_one(doc_in)
    await log_event(
        "API_KEY_CREATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"api_key:{res.inserted_id}",
        meta={"name": name, "key_prefix": key_prefix},
        request_id=_rid(request),
    )
    return {
        "id": str(res.inserted_id),
        "name": name,
        "key_prefix": key_prefix,
        "api_key": raw_key,
        "scopes": scopes,
        "active": True,
        "note": "Copy this key now; it will not be shown again.",
    }


@router.delete("/api-keys/{key_id}")
async def revoke_api_key(
    key_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "public_api")
    oid = parse_object_id(key_id, "api_key")
    res = await db.api_keys.update_one(
        {"_id": oid, "organization_id": ctx.organization_id},
        {"$set": {"active": False, "revoked_at": datetime.utcnow()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="API key not found")
    await log_event(
        "API_KEY_REVOKED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"api_key:{key_id}",
        request_id=_rid(request),
    )
    return {"revoked": True, "id": key_id}


@router.get("/webhooks")
async def list_webhooks(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "webhooks")
    rows = await db.webhooks.find({"organization_id": ctx.organization_id}).sort("created_at", -1).to_list(None)
    sanitized = [
        {k: v for k, v in _serialize(r).items() if k != "secret_hash"}
        for r in rows
    ]
    return {"webhooks": sanitized}


@router.post("/webhooks")
async def create_webhook(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "webhooks")
    url = (body.get("url") or "").strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        raise HTTPException(status_code=422, detail="Webhook url must start with https:// or http://")
    events = list(body.get("events") or ["task.transitioned"])
    raw_secret = f"whsec_{secrets.token_urlsafe(24)}"
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    doc_in = {
        "organization_id": ctx.organization_id,
        "url": url,
        "events": events,
        "secret_hash": secret_hash,
        "active": True,
        "last_delivery": None,
        "created_by": current_user.id,
        "created_at": datetime.utcnow(),
    }
    res = await db.webhooks.insert_one(doc_in)
    await log_event(
        "WEBHOOK_CREATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"webhook:{res.inserted_id}",
        meta={"url": url, "events": events},
        request_id=_rid(request),
    )
    return {
        "id": str(res.inserted_id),
        "url": url,
        "events": events,
        "signing_secret": raw_secret,
        "active": True,
        "note": "Save this signing secret now; it will not be shown again.",
    }


@router.delete("/webhooks/{webhook_id}")
async def delete_webhook(
    webhook_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_rbac")),
):
    db = await get_database()
    await _require_enterprise_feature(db, ctx, current_user.id, "webhooks")
    oid = parse_object_id(webhook_id, "webhook")
    res = await db.webhooks.delete_one({"_id": oid, "organization_id": ctx.organization_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Webhook not found")
    await log_event(
        "WEBHOOK_DELETED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"webhook:{webhook_id}",
        request_id=_rid(request),
    )
    return {"deleted": True, "id": webhook_id}
