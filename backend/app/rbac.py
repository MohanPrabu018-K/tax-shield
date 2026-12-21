"""Granular RBAC, multi-tenant context, client/engagement ACLs, and access logging.

Implements the 12 canonical TaxShield Professional roles (with legacy aliases),
permission matrix, permission templates, lazy default organization/membership
provisioning, MFA prioritization metadata, and security access logs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from bson import ObjectId
from fastapi import Depends, HTTPException, Request

from app.audit import log_event
from app.auth import get_current_active_user
from app.database import get_database
from app.models import User


CANONICAL_ROLES: tuple[str, ...] = (
    "firm_owner",
    "managing_partner",
    "partner",
    "manager",
    "ca",
    "accountant",
    "audit_staff",
    "gst_specialist",
    "tax_specialist",
    "practice_admin",
    "client",
    "viewer",
)

ROLE_ALIASES: dict[str, str] = {
    "owner": "firm_owner",
    "admin": "practice_admin",
    "employee": "accountant",
    "ca_partner": "firm_owner",
}

ROLE_METADATA: dict[str, dict[str, Any]] = {
    "firm_owner": {
        "label": "Firm Owner",
        "description": "Full firm ownership, RBAC, billing, vault unlock, and statutory sign-off.",
        "is_firm_wide": True,
    },
    "managing_partner": {
        "label": "Managing Partner",
        "description": "Firm-wide leadership, RBAC governance, billing, and final partner sign-off.",
        "is_firm_wide": True,
    },
    "partner": {
        "label": "Partner",
        "description": "Firm-wide client visibility, SQC-1 approval, UDIN recording, and vault access.",
        "is_firm_wide": True,
    },
    "manager": {
        "label": "Manager",
        "description": "Assigned-client oversight, workpaper preparation, review approval, and read-only fee view.",
        "is_firm_wide": False,
    },
    "ca": {
        "label": "Chartered Accountant (CA)",
        "description": "Assigned clients, SQC-1 review approval, audit sign-off, UDIN, and vault unlock.",
        "is_firm_wide": False,
    },
    "accountant": {
        "label": "Accountant",
        "description": "Assigned-client bookkeeping, Tally sync, GST/TDS/ITR preparation, and task transitions.",
        "is_firm_wide": False,
    },
    "audit_staff": {
        "label": "Audit Staff",
        "description": "Assigned-client SA 230 audit workpapers, evidence, and notice draft preparation.",
        "is_firm_wide": False,
    },
    "gst_specialist": {
        "label": "GST Specialist",
        "description": "Assigned-client GST desk, 8-way reconciliation, GST exports, and GST notices.",
        "is_firm_wide": False,
    },
    "tax_specialist": {
        "label": "Tax Specialist",
        "description": "Assigned-client Income Tax, TDS, Advance Tax, statutory exports, and tax notices.",
        "is_firm_wide": False,
    },
    "practice_admin": {
        "label": "Practice Administrator",
        "description": "Firm operations, RBAC member management, billing, fee invoicing, and client onboarding.",
        "is_firm_wide": True,
    },
    "client": {
        "label": "Client",
        "description": "Client Portal access strictly scoped to their own linked client workspace.",
        "is_firm_wide": False,
    },
    "viewer": {
        "label": "Viewer",
        "description": "Read-only observer strictly scoped to assigned clients or linked portal.",
        "is_firm_wide": False,
    },
}

FIRM_WIDE_ROLES: set[str] = {
    "firm_owner",
    "managing_partner",
    "partner",
    "practice_admin",
}

CLIENT_SCOPED_ROLES: set[str] = {
    "manager",
    "ca",
    "accountant",
    "audit_staff",
    "gst_specialist",
    "tax_specialist",
    "client",
    "viewer",
}

PRIVILEGED_MFA_ROLES: set[str] = {
    "firm_owner",
    "managing_partner",
    "partner",
    "practice_admin",
}

ALL_PERMISSIONS: tuple[str, ...] = (
    "firm:manage_rbac",
    "firm:manage_billing",
    "firm:manage_branches",
    "firm:manage_settings",
    "clients:read",
    "clients:write",
    "clients:bulk_import",
    "tasks:read",
    "tasks:write",
    "tasks:transition",
    "reviews:read",
    "reviews:approve",
    "workpapers:read",
    "workpapers:write",
    "workpapers:signoff",
    "udin:record",
    "gst:desk",
    "tax:desk",
    "tds:desk",
    "statutory:export",
    "notices:read",
    "notices:write",
    "notices:approve",
    "practice_finance:read",
    "practice_finance:write",
    "vault:read_masked",
    "vault:unlock",
    "docs:read",
    "docs:restricted_read",
    "docs:write",
    "comms:send",
    "tally:sync",
    "mca:manage",
    "portal:access",
)

VIEWER_READ_ONLY_PERMISSIONS: set[str] = {
    "clients:read",
    "tasks:read",
    "reviews:read",
    "workpapers:read",
    "notices:read",
    "docs:read",
    "portal:access",
}

CLIENT_PORTAL_PERMISSIONS: set[str] = {
    "clients:read",
    "tasks:read",
    "docs:read",
    "docs:write",
    "portal:access",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "firm_owner": set(ALL_PERMISSIONS),
    "managing_partner": set(ALL_PERMISSIONS),
    "partner": {
        "clients:read",
        "clients:write",
        "clients:bulk_import",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "reviews:approve",
        "workpapers:read",
        "workpapers:write",
        "workpapers:signoff",
        "udin:record",
        "gst:desk",
        "tax:desk",
        "tds:desk",
        "statutory:export",
        "notices:read",
        "notices:write",
        "notices:approve",
        "practice_finance:read",
        "practice_finance:write",
        "vault:read_masked",
        "vault:unlock",
        "docs:read",
        "docs:restricted_read",
        "docs:write",
        "comms:send",
        "tally:sync",
        "mca:manage",
        "portal:access",
    },
    "manager": {
        "clients:read",
        "clients:write",
        "clients:bulk_import",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "reviews:approve",
        "workpapers:read",
        "workpapers:write",
        "gst:desk",
        "tax:desk",
        "tds:desk",
        "statutory:export",
        "notices:read",
        "notices:write",
        "notices:approve",
        "practice_finance:read",
        "docs:read",
        "docs:restricted_read",
        "docs:write",
        "comms:send",
        "tally:sync",
        "mca:manage",
    },
    "ca": {
        "clients:read",
        "clients:write",
        "clients:bulk_import",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "reviews:approve",
        "workpapers:read",
        "workpapers:write",
        "workpapers:signoff",
        "udin:record",
        "gst:desk",
        "tax:desk",
        "tds:desk",
        "statutory:export",
        "notices:read",
        "notices:write",
        "notices:approve",
        "vault:read_masked",
        "vault:unlock",
        "docs:read",
        "docs:restricted_read",
        "docs:write",
        "comms:send",
        "tally:sync",
        "mca:manage",
        "portal:access",
    },
    "accountant": {
        "clients:read",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "workpapers:read",
        "workpapers:write",
        "gst:desk",
        "tax:desk",
        "tds:desk",
        "statutory:export",
        "notices:read",
        "notices:write",
        "docs:read",
        "docs:write",
        "tally:sync",
    },
    "audit_staff": {
        "clients:read",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "workpapers:read",
        "workpapers:write",
        "notices:read",
        "notices:write",
        "docs:read",
        "docs:restricted_read",
        "docs:write",
    },
    "gst_specialist": {
        "clients:read",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "gst:desk",
        "statutory:export",
        "notices:read",
        "notices:write",
        "docs:read",
        "docs:write",
        "comms:send",
        "tally:sync",
    },
    "tax_specialist": {
        "clients:read",
        "tasks:read",
        "tasks:write",
        "tasks:transition",
        "reviews:read",
        "tax:desk",
        "tds:desk",
        "statutory:export",
        "notices:read",
        "notices:write",
        "docs:read",
        "docs:write",
        "comms:send",
        "tally:sync",
    },
    "practice_admin": {
        "firm:manage_rbac",
        "firm:manage_billing",
        "firm:manage_branches",
        "firm:manage_settings",
        "clients:read",
        "clients:write",
        "clients:bulk_import",
        "tasks:read",
        "reviews:read",
        "notices:read",
        "practice_finance:read",
        "practice_finance:write",
        "vault:read_masked",
        "docs:read",
        "docs:write",
        "comms:send",
        "mca:manage",
    },
    "client": set(CLIENT_PORTAL_PERMISSIONS),
    "viewer": set(VIEWER_READ_ONLY_PERMISSIONS),
}

DEFAULT_TEMPLATES: dict[str, dict[str, Any]] = {
    role: {
        "name": ROLE_METADATA[role]["label"],
        "description": ROLE_METADATA[role]["description"],
        "role": role,
        "permissions": sorted(ROLE_PERMISSIONS[role]),
    }
    for role in CANONICAL_ROLES
}

DEFAULT_TEMPLATES.update(
    {
        "audit_senior": {
            "name": "Audit Senior",
            "description": "SA 230 audit workpapers, restricted audit memos, and task transitions.",
            "role": "audit_staff",
            "permissions": sorted(
                {
                    "clients:read",
                    "tasks:read",
                    "tasks:write",
                    "tasks:transition",
                    "reviews:read",
                    "workpapers:read",
                    "workpapers:write",
                    "docs:read",
                    "docs:restricted_read",
                    "docs:write",
                }
            ),
        },
        "junior_preparer": {
            "name": "Junior Preparer",
            "description": "Restricted preparation scope without restricted documents or approvals.",
            "role": "accountant",
            "permissions": sorted(
                {
                    "clients:read",
                    "tasks:read",
                    "tasks:write",
                    "tasks:transition",
                    "docs:read",
                    "docs:write",
                    "tally:sync",
                }
            ),
        },
        "gst_filing_desk": {
            "name": "GST Filing Desk",
            "description": "Focused GST reconciliation, GSTR JSON preparation, and GST notices.",
            "role": "gst_specialist",
            "permissions": sorted(ROLE_PERMISSIONS["gst_specialist"]),
        },
        "direct_tax_desk": {
            "name": "Direct Tax & TDS Desk",
            "description": "Income tax, TDS, Advance Tax, and direct tax notice drafting.",
            "role": "tax_specialist",
            "permissions": sorted(ROLE_PERMISSIONS["tax_specialist"]),
        },
    }
)


def normalize_role(role: Optional[str], *, strict: bool = False, default: str = "viewer") -> str:
    if not role:
        if strict:
            raise ValueError("Role is required")
        return default
    raw = str(role).strip().lower()
    mapped = ROLE_ALIASES.get(raw, raw)
    if mapped in CANONICAL_ROLES:
        return mapped
    if strict:
        raise ValueError(f"Unsupported role '{role}'. Must be one of: {', '.join(CANONICAL_ROLES)}")
    return default


def resolve_permissions(
    role: str,
    permission_template: Optional[str] = None,
    custom_permissions: Optional[Iterable[str]] = None,
) -> set[str]:
    canonical = normalize_role(role)
    if canonical == "viewer":
        return set(VIEWER_READ_ONLY_PERMISSIONS)
    if canonical == "client":
        perms = set(CLIENT_PORTAL_PERMISSIONS)
        if custom_permissions:
            perms |= {p for p in custom_permissions if p in CLIENT_PORTAL_PERMISSIONS}
        return perms

    if permission_template and permission_template in DEFAULT_TEMPLATES:
        perms = set(DEFAULT_TEMPLATES[permission_template]["permissions"])
    else:
        perms = set(ROLE_PERMISSIONS.get(canonical, set()))

    if custom_permissions:
        valid = set(ALL_PERMISSIONS)
        perms |= {p for p in custom_permissions if p in valid}
    return perms


@dataclass
class TenantContext:
    user_id: Any
    organization_id: Any
    role: str
    branch_id: Optional[str] = None
    assigned_client_ids: list[str] = field(default_factory=list)
    assigned_engagement_ids: list[str] = field(default_factory=list)
    permissions: set[str] = field(default_factory=set)
    client_user_client_id: Optional[str] = None
    mfa_enabled: bool = False
    mfa_recommended: bool = False
    require_mfa_for_privileged_roles: bool = False
    organization_name: str = ""
    plan: str = "free"
    trial_ends_at: Optional[datetime] = None

    def has_permission(self, perm: str) -> bool:
        return perm in self.permissions

    def is_firm_wide(self) -> bool:
        return self.role in FIRM_WIDE_ROLES

    @property
    def user_id_str(self) -> str:
        return str(self.user_id)

    @property
    def organization_id_str(self) -> str:
        return str(self.organization_id)


def _request_id(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    return getattr(getattr(request, "state", None), "request_id", None)


async def record_access_log(
    db,
    *,
    organization_id: Any,
    user_id: Any,
    email: Optional[str],
    event: str,
    request: Optional[Request] = None,
    meta: Optional[dict[str, Any]] = None,
) -> None:
    """Persist security/access telemetry to `db.access_logs` (best-effort)."""
    if db is None:
        return
    try:
        ip = None
        user_agent = None
        if request is not None:
            ip = request.client.host if request.client else None
            user_agent = request.headers.get("user-agent")
        await db.access_logs.insert_one(
            {
                "organization_id": organization_id,
                "user_id": user_id,
                "email": email,
                "event": event,
                "ip": ip,
                "user_agent": user_agent,
                "request_id": _request_id(request),
                "meta": meta or {},
                "created_at": datetime.utcnow(),
            }
        )
    except Exception:
        pass


async def _ensure_membership(db, current_user: User) -> tuple[dict, dict]:
    """Load or lazily provision default Organization + firm_owner Membership."""
    uid = current_user.id
    membership = await db.memberships.find_one({"$or": [{"user_id": uid}, {"user_id": str(uid)}]})
    if membership is not None:
        if membership.get("active") is False:
            raise HTTPException(status_code=403, detail="Your organization membership is inactive")
        org_id = membership.get("organization_id")
        org = await db.organizations.find_one({"_id": org_id}) if org_id else None
        if org is None:
            now = datetime.utcnow()
            org = {
                "_id": org_id or ObjectId(),
                "name": getattr(current_user, "firm_name", None) or f"{current_user.name or current_user.email}'s Practice",
                "plan": "free",
                "trial_ends_at": now + timedelta(days=14),
                "require_mfa_for_privileged_roles": False,
                "created_at": now,
                "updated_at": now,
            }
            try:
                await db.organizations.insert_one(org)
            except Exception:
                org = await db.organizations.find_one({"_id": org["_id"]}) or org
        return membership, org

    now = datetime.utcnow()
    existing_org_id = getattr(current_user, "organization_id", None)
    org = None
    if existing_org_id:
        oid = ObjectId(str(existing_org_id)) if ObjectId.is_valid(str(existing_org_id)) else existing_org_id
        org = await db.organizations.find_one({"_id": oid})

    if org is None:
        org_doc = {
            "name": getattr(current_user, "firm_name", None)
            or f"{current_user.name or current_user.email}'s Practice",
            "plan": "free",
            "trial_ends_at": now + timedelta(days=14),
            "require_mfa_for_privileged_roles": False,
            "created_by": uid,
            "created_at": now,
            "updated_at": now,
        }
        res = await db.organizations.insert_one(org_doc)
        org_doc["_id"] = res.inserted_id
        org = org_doc

    raw_role = getattr(current_user, "role", None)
    default_role = normalize_role(raw_role, default="firm_owner") if raw_role else "firm_owner"
    mem_doc = {
        "organization_id": org["_id"],
        "user_id": uid,
        "role": default_role,
        "branch_id": getattr(current_user, "branch_id", None),
        "permission_template": default_role,
        "custom_permissions": [],
        "active": True,
        "created_at": now,
    }
    try:
        res_m = await db.memberships.insert_one(mem_doc)
        mem_doc["_id"] = res_m.inserted_id
    except Exception:
        existing_mem = await db.memberships.find_one({"organization_id": org["_id"], "user_id": uid})
        if existing_mem:
            mem_doc = existing_mem

    return mem_doc, org


async def get_tenant_context(current_user: User = Depends(get_current_active_user)) -> TenantContext:
    """Resolve authenticated user's Organization, Role, Permissions, and ACL scope."""
    db = await get_database()
    membership, org = await _ensure_membership(db, current_user)
    org_id = org["_id"]

    role = normalize_role(membership.get("role"), default="viewer")
    permissions = resolve_permissions(
        role,
        permission_template=membership.get("permission_template"),
        custom_permissions=membership.get("custom_permissions"),
    )

    uid_match = {"$in": [current_user.id, str(current_user.id)]}
    org_match = {"$in": [org_id, str(org_id)]}

    ca_rows = await db.client_assignments.find(
        {"organization_id": org_match, "user_id": uid_match}
    ).to_list(None)
    assigned_client_ids = [str(r["client_id"]) for r in ca_rows if r.get("client_id")]

    ea_rows = await db.engagement_assignments.find(
        {"organization_id": org_match, "user_id": uid_match}
    ).to_list(None)
    assigned_engagement_ids = [str(r["engagement_id"]) for r in ea_rows if r.get("engagement_id")]

    client_user_client_id: Optional[str] = None
    linked_client = await db.clients.find_one(
        {
            "$or": [
                {"organization_id": org_match, "client_user_id": current_user.id},
                {"organization_id": org_match, "client_user_id": str(current_user.id)},
                {"client_user_id": current_user.id},
                {"client_user_id": str(current_user.id)},
            ]
        }
    )
    if linked_client:
        client_user_client_id = str(linked_client["_id"])
        if client_user_client_id not in assigned_client_ids:
            assigned_client_ids.append(client_user_client_id)

    mfa_enabled = bool(getattr(current_user, "mfa_enabled", False))
    require_mfa_policy = bool(org.get("require_mfa_for_privileged_roles", False))
    mfa_recommended = role in PRIVILEGED_MFA_ROLES and not mfa_enabled

    return TenantContext(
        user_id=current_user.id,
        organization_id=org_id,
        role=role,
        branch_id=membership.get("branch_id"),
        assigned_client_ids=assigned_client_ids,
        assigned_engagement_ids=assigned_engagement_ids,
        permissions=permissions,
        client_user_client_id=client_user_client_id,
        mfa_enabled=mfa_enabled,
        mfa_recommended=mfa_recommended,
        require_mfa_for_privileged_roles=require_mfa_policy,
        organization_name=org.get("name", ""),
        plan=org.get("plan", "free"),
        trial_ends_at=org.get("trial_ends_at"),
    )


def require_permission(perm: str, *, require_mfa_if_policy: bool = False):
    """FastAPI dependency enforcing an RBAC permission (403 + ACCESS_DENIED log)."""

    async def _dependency(
        request: Request,
        ctx: TenantContext = Depends(get_tenant_context),
        current_user: User = Depends(get_current_active_user),
    ) -> TenantContext:
        db = await get_database()
        if not ctx.has_permission(perm):
            await record_access_log(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                email=current_user.email,
                event="ACCESS_DENIED",
                request=request,
                meta={"permission": perm, "role": ctx.role, "path": str(request.url.path)},
            )
            await log_event(
                "ACCESS_DENIED",
                user_id=ctx.user_id,
                organization_id=ctx.organization_id,
                obj=str(request.url.path),
                meta={"permission": perm, "role": ctx.role},
                request_id=_request_id(request),
            )
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: role '{ctx.role}' lacks required permission '{perm}'",
            )

        if (
            require_mfa_if_policy
            and ctx.require_mfa_for_privileged_roles
            and ctx.role in PRIVILEGED_MFA_ROLES
            and not ctx.mfa_enabled
        ):
            await record_access_log(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                email=current_user.email,
                event="ACCESS_DENIED",
                request=request,
                meta={"reason": "MFA_REQUIRED", "permission": perm, "role": ctx.role},
            )
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "MFA_REQUIRED",
                    "message": "Firm security policy requires MFA enabled for privileged roles.",
                },
            )
        return ctx

    return _dependency


async def check_client_access(
    db,
    ctx: TenantContext,
    client_id: str,
    *,
    request: Optional[Request] = None,
    email: Optional[str] = None,
) -> None:
    """Verify tenant & client-assignment access for `client_id`."""
    cid_str = str(client_id)
    if ObjectId.is_valid(cid_str):
        client_doc = await db.clients.find_one({"_id": ObjectId(cid_str)})
        if client_doc and client_doc.get("organization_id"):
            if str(client_doc["organization_id"]) != ctx.organization_id_str:
                await record_access_log(
                    db,
                    organization_id=ctx.organization_id,
                    user_id=ctx.user_id,
                    email=email,
                    event="ACCESS_DENIED",
                    request=request,
                    meta={"client_id": cid_str, "reason": "cross_tenant"},
                )
                raise HTTPException(status_code=403, detail="Forbidden: cross-organization client access")

    if ctx.is_firm_wide():
        return

    allowed = set(ctx.assigned_client_ids)
    if ctx.client_user_client_id:
        allowed.add(ctx.client_user_client_id)

    if cid_str not in allowed:
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=email,
            event="ACCESS_DENIED",
            request=request,
            meta={"client_id": cid_str, "role": ctx.role, "reason": "unassigned_client"},
        )
        await log_event(
            "ACCESS_DENIED",
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            obj=f"client:{cid_str}",
            meta={"role": ctx.role, "reason": "unassigned_client"},
            request_id=_request_id(request),
        )
        raise HTTPException(
            status_code=403,
            detail="Forbidden: you are not assigned to this client",
        )


def require_client_access(param_name: str = "client_id"):
    """FastAPI dependency enforcing client-level assignment scope."""

    async def _dependency(
        request: Request,
        ctx: TenantContext = Depends(get_tenant_context),
        current_user: User = Depends(get_current_active_user),
    ) -> TenantContext:
        raw_cid = request.path_params.get(param_name) or request.query_params.get(param_name)
        if not raw_cid:
            raise HTTPException(status_code=400, detail=f"Missing {param_name}")
        db = await get_database()
        await check_client_access(db, ctx, str(raw_cid), request=request, email=current_user.email)
        return ctx

    return _dependency


async def check_engagement_access(
    db,
    ctx: TenantContext,
    engagement_id: str,
    *,
    request: Optional[Request] = None,
    email: Optional[str] = None,
) -> None:
    """Verify tenant & engagement-level assignment scope."""
    eid_str = str(engagement_id)
    eng_doc = None
    if ObjectId.is_valid(eid_str):
        eng_doc = await db.engagements.find_one({"_id": ObjectId(eid_str)})
        if eng_doc and eng_doc.get("organization_id"):
            if str(eng_doc["organization_id"]) != ctx.organization_id_str:
                await record_access_log(
                    db,
                    organization_id=ctx.organization_id,
                    user_id=ctx.user_id,
                    email=email,
                    event="ACCESS_DENIED",
                    request=request,
                    meta={"engagement_id": eid_str, "reason": "cross_tenant"},
                )
                raise HTTPException(status_code=403, detail="Forbidden: cross-organization engagement access")

    if ctx.is_firm_wide():
        return

    if ctx.role in ("client", "viewer"):
        # Clients/viewers can only access engagements linked to their assigned/linked client
        if eng_doc and eng_doc.get("client_id"):
            await check_client_access(db, ctx, str(eng_doc["client_id"]), request=request, email=email)
            return
        if eid_str not in ctx.assigned_engagement_ids:
            await record_access_log(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                email=email,
                event="ACCESS_DENIED",
                request=request,
                meta={"engagement_id": eid_str, "role": ctx.role, "reason": "unassigned_engagement"},
            )
            raise HTTPException(status_code=403, detail="Forbidden: not assigned to this engagement")
        return

    # If engagement_assignments exist for this engagement or user, enforce explicit engagement ACL;
    # otherwise fall back to client-level assignment on the engagement's client_id.
    has_eng_acls = bool(ctx.assigned_engagement_ids) or (
        await db.engagement_assignments.count_documents(
            {"organization_id": ctx.organization_id, "engagement_id": eid_str}
        )
        > 0
    )
    if has_eng_acls:
        if eid_str not in ctx.assigned_engagement_ids:
            await record_access_log(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                email=email,
                event="ACCESS_DENIED",
                request=request,
                meta={"engagement_id": eid_str, "role": ctx.role, "reason": "unassigned_engagement"},
            )
            raise HTTPException(status_code=403, detail="Forbidden: you are not assigned to this engagement")
        return

    if eng_doc and eng_doc.get("client_id"):
        await check_client_access(db, ctx, str(eng_doc["client_id"]), request=request, email=email)
        return

    if eid_str not in ctx.assigned_engagement_ids:
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=email,
            event="ACCESS_DENIED",
            request=request,
            meta={"engagement_id": eid_str, "role": ctx.role, "reason": "unassigned_engagement"},
        )
        raise HTTPException(status_code=403, detail="Forbidden: you are not assigned to this engagement")


def require_engagement_access(param_name: str = "engagement_id"):
    """FastAPI dependency enforcing engagement-level assignment scope."""

    async def _dependency(
        request: Request,
        ctx: TenantContext = Depends(get_tenant_context),
        current_user: User = Depends(get_current_active_user),
    ) -> TenantContext:
        raw_eid = request.path_params.get(param_name) or request.query_params.get(param_name)
        if not raw_eid:
            raise HTTPException(status_code=400, detail=f"Missing {param_name}")
        db = await get_database()
        await check_engagement_access(db, ctx, str(raw_eid), request=request, email=current_user.email)
        return ctx

    return _dependency


def enforce_maker_checker(actor_user_id: Any, preparer_user_id: Any, label: str = "item") -> None:
    """SQC-1 / Maker-Checker rule: reviewer/approver must not be the preparer."""
    if preparer_user_id is not None and str(actor_user_id) == str(preparer_user_id):
        raise HTTPException(
            status_code=403,
            detail=f"SQC-1 violation: preparer cannot self-approve their own {label}",
        )
