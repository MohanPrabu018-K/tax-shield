"""Notice & Litigation Management API Router (Phase 2).

Mounts under `/api/practice/notices/*` via `main.py` (M7 integration).
Enforces:
- SaaS plan gating (`notices` feature via `commerce.require_plan_feature`)
- Granular RBAC (`notices:read`, `notices:write`, `notices:approve`)
- Client-level ACL (`check_client_access`)
- Maker-Checker approval gate (`enforce_maker_checker`)
- Manual-only portal submission disclaimer (never auto-submits)
- Activity trail (`db.notice_activities`) & immutable audit events (`db.audit_events`)
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request

from app import commerce
from app import notices as N
from app.audit import log_event
from app.auth import get_current_active_user
from app.database import get_database
from app.models import User
from app.pagination import paginate
from app.rbac import (
    TenantContext,
    check_client_access,
    enforce_maker_checker,
    get_tenant_context,
    record_access_log,
    require_permission,
)
from app.validation import parse_object_id

router = APIRouter(prefix="/api/practice/notices", tags=["Notices & Litigation"])


def _rid(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


async def _require_notices_plan(
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    current_user: User = Depends(get_current_active_user),
):
    """Gate all notice routes behind `commerce.require_plan_feature('notices')`."""
    request.state.organization_id = ctx.organization_id
    dep = commerce.require_plan_feature("notices")
    return await dep(request=request, current_user=current_user)


def _org_match(organization_id: Any) -> dict[str, Any]:
    raw_str = str(organization_id)
    vals: list[Any] = [raw_str]
    if ObjectId.is_valid(raw_str):
        vals.append(ObjectId(raw_str))
    return {"$in": vals}


async def _load_notice_or_404(
    db,
    notice_id: str,
    ctx: TenantContext,
    *,
    request: Optional[Request] = None,
    email: Optional[str] = None,
) -> dict[str, Any]:
    oid = parse_object_id(notice_id, "notice")
    doc = await db.notices.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Notice not found")
    if doc.get("organization_id") is not None and str(doc["organization_id"]) != ctx.organization_id_str:
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=email,
            event="ACCESS_DENIED",
            request=request,
            meta={"notice_id": notice_id, "reason": "cross_tenant"},
        )
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization notice access")
    if doc.get("client_id"):
        await check_client_access(db, ctx, str(doc["client_id"]), request=request, email=email)
    return doc


async def _clients_name_map(db, notices: list[dict[str, Any]]) -> dict[str, str]:
    cids: list[ObjectId] = []
    for n in notices:
        cid = str(n.get("client_id") or "")
        if ObjectId.is_valid(cid):
            cids.append(ObjectId(cid))
    out: dict[str, str] = {}
    if cids:
        for c in await db.clients.find({"_id": {"$in": cids}}).to_list(None):
            out[str(c["_id"])] = c.get("name") or ""
    return out


async def _record_activity(
    db,
    *,
    organization_id: Any,
    notice_id: str,
    actor: User,
    actor_role: str,
    action: str,
    notes: str = "",
    meta: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    entry = {
        "organization_id": organization_id,
        "notice_id": str(notice_id),
        "actor_id": actor.id,
        "actor_name": actor.name or actor.email,
        "actor_role": actor_role,
        "action": action,
        "notes": notes,
        "meta": meta or {},
        "created_at": datetime.now(timezone.utc),
    }
    res = await db.notice_activities.insert_one(entry)
    entry["_id"] = res.inserted_id
    return entry


def _serialize_activity(doc: dict[str, Any]) -> dict[str, Any]:
    return N.serialize_notice(doc)


def _allowed_clients_filter(ctx: TenantContext) -> Optional[dict[str, Any]]:
    if ctx.is_firm_wide():
        return None
    allowed = list(set(ctx.assigned_client_ids + ([ctx.client_user_client_id] if ctx.client_user_client_id else [])))
    return {"$in": allowed}


# ---------------------------------------------------------------------------
# 1. Dashboard & Listing
# ---------------------------------------------------------------------------

@router.get("/dashboard")
async def get_notices_dashboard(
    request: Request,
    within_days: int = 14,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:read")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    q: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    client_filter = _allowed_clients_filter(ctx)
    if client_filter is not None:
        q["client_id"] = client_filter

    rows = await db.notices.find(q).sort("reply_deadline", 1).to_list(None)
    names = await _clients_name_map(db, rows)
    serialized = [N.serialize_notice(r, client_name=names.get(str(r.get("client_id") or ""))) for r in rows]
    return N.compute_notice_dashboard(serialized, upcoming_window_days=within_days)


@router.get("")
async def list_notices(
    request: Request,
    client_id: Optional[str] = None,
    domain: Optional[str] = None,
    status: Optional[str] = None,
    assigned_to: Optional[str] = None,
    search: Optional[str] = None,
    skip: Optional[int] = None,
    limit: Optional[int] = None,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:read")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    q: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}

    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
        q["client_id"] = str(client_id)
    else:
        client_filter = _allowed_clients_filter(ctx)
        if client_filter is not None:
            q["client_id"] = client_filter

    if domain:
        try:
            q["domain"] = N.normalize_domain(domain)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    if status:
        try:
            q["status"] = N.normalize_status(status)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    if assigned_to:
        q["assigned_to"] = {"$regex": assigned_to.strip(), "$options": "i"}

    if search:
        term = search.strip()
        q["$or"] = [
            {"reference_number": {"$regex": term, "$options": "i"}},
            {"issuing_authority": {"$regex": term, "$options": "i"}},
            {"section": {"$regex": term, "$options": "i"}},
            {"subject": {"$regex": term, "$options": "i"}},
        ]

    rows = await db.notices.find(q).sort("created_at", -1).to_list(None)
    names = await _clients_name_map(db, rows)
    paged = paginate(rows, skip, limit)
    return [N.serialize_notice(r, client_name=names.get(str(r.get("client_id") or ""))) for r in paged]


# ---------------------------------------------------------------------------
# 2. Create, Detail & Update
# ---------------------------------------------------------------------------

@router.post("", status_code=201)
async def create_notice(
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:write")),
    current_user: User = Depends(get_current_active_user),
):
    try:
        validated = N.validate_notice_create(body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    db = await get_database()
    cid = validated["client_id"]
    if ObjectId.is_valid(cid):
        client_doc = await db.clients.find_one({"_id": ObjectId(cid)})
        if not client_doc:
            raise HTTPException(status_code=404, detail="Client not found")
        if client_doc.get("organization_id") is not None and str(client_doc["organization_id"]) != ctx.organization_id_str:
            raise HTTPException(status_code=403, detail="Forbidden: cross-organization client access")
        client_name = client_doc.get("name") or ""
    else:
        client_doc = await db.clients.find_one(
            {"_id": cid, "organization_id": _org_match(ctx.organization_id)}
        )
        if not client_doc:
            raise HTTPException(status_code=404, detail="Client not found")
        client_name = client_doc.get("name") or ""

    await check_client_access(db, ctx, cid, request=request, email=current_user.email)

    validated["organization_id"] = ctx.organization_id
    validated["user_id"] = current_user.id
    validated["created_by"] = current_user.id
    validated["created_by_name"] = current_user.name or current_user.email
    if validated.get("draft_reply"):
        validated["draft_author_id"] = current_user.id
        validated["draft_author_name"] = current_user.name or current_user.email

    res = await db.notices.insert_one(validated)
    validated["_id"] = res.inserted_id
    nid = str(res.inserted_id)

    await _record_activity(
        db,
        organization_id=ctx.organization_id,
        notice_id=nid,
        actor=current_user,
        actor_role=ctx.role,
        action="NOTICE_CREATED",
        notes=f"Notice {validated['reference_number']} ({validated['domain']}) created",
        meta={"domain": validated["domain"], "status": validated["status"], "client_id": cid},
    )
    await log_event(
        "NOTICE_CREATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"notice:{nid}",
        meta={
            "reference_number": validated["reference_number"],
            "domain": validated["domain"],
            "client_id": cid,
        },
        request_id=_rid(request),
    )

    return N.serialize_notice(validated, client_name=client_name)


@router.get("/{notice_id}")
async def get_notice(
    notice_id: str,
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:read")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    notice = await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)
    names = await _clients_name_map(db, [notice])
    return N.serialize_notice(notice, client_name=names.get(str(notice.get("client_id") or "")))


@router.patch("/{notice_id}")
async def update_notice(
    notice_id: str,
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:write")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    notice = await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)

    updates: dict[str, Any] = {}
    now = datetime.now(timezone.utc)

    if "domain" in body and body["domain"] is not None:
        try:
            updates["domain"] = N.normalize_domain(body["domain"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    for text_field in ("reference_number", "issuing_authority", "section", "assessment_year", "subject"):
        if text_field in body and body[text_field] is not None:
            val = str(body[text_field]).strip()
            if text_field in ("reference_number", "issuing_authority") and not val:
                raise HTTPException(status_code=422, detail=f"{text_field} cannot be empty")
            updates[text_field] = val

    for date_field in ("issue_date", "receipt_date", "reply_deadline", "next_hearing_date"):
        if date_field in body:
            try:
                updates[date_field] = N.parse_iso_date(body[date_field], date_field)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc))

    eff_issue = updates.get("issue_date", notice.get("issue_date"))
    eff_receipt = updates.get("receipt_date", notice.get("receipt_date"))
    if eff_issue and eff_receipt and eff_receipt < eff_issue:
        raise HTTPException(status_code=422, detail="receipt_date cannot be earlier than issue_date")

    for opt_field in ("assigned_to", "reviewer_id", "branch_id"):
        if opt_field in body:
            updates[opt_field] = str(body[opt_field]).strip() or None if body[opt_field] is not None else None

    if "supporting_doc_ids" in body:
        try:
            updates["supporting_doc_ids"] = N._clean_doc_ids(body["supporting_doc_ids"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    if "final_response_ref" in body and body["final_response_ref"] is not None:
        updates["final_response_ref"] = str(body["final_response_ref"]).strip() or None

    draft_changed = False
    if "draft_reply" in body and body["draft_reply"] is not None:
        new_draft = str(body["draft_reply"]).strip()
        if new_draft != (notice.get("draft_reply") or ""):
            draft_changed = True
            updates["draft_reply"] = new_draft
            updates["draft_version"] = int(notice.get("draft_version") or 0) + 1
            updates["draft_author_id"] = current_user.id
            updates["draft_author_name"] = current_user.name or current_user.email
            updates["draft_updated_at"] = now
            # Editing draft invalidates prior approval so stale approval cannot apply
            updates["approved_by"] = None
            updates["approved_by_name"] = None
            updates["approved_at"] = None
            updates["approval_notes"] = None

    old_status = notice.get("status", "NEW")
    status_changed = False
    approved_via_patch = False

    if "status" in body and body["status"] is not None:
        try:
            target_status = N.normalize_status(body["status"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        if target_status != old_status:
            if not N.can_transition_status(old_status, target_status):
                raise HTTPException(
                    status_code=422,
                    detail=f"Illegal notice status transition from '{old_status}' to '{target_status}'",
                )

            if target_status == "APPROVED_TO_SUBMIT":
                if not ctx.has_permission("notices:approve"):
                    await record_access_log(
                        db,
                        organization_id=ctx.organization_id,
                        user_id=ctx.user_id,
                        email=current_user.email,
                        event="ACCESS_DENIED",
                        request=request,
                        meta={"permission": "notices:approve", "notice_id": notice_id},
                    )
                    raise HTTPException(
                        status_code=403,
                        detail=f"Forbidden: role '{ctx.role}' lacks 'notices:approve' permission",
                    )
                eff_draft = updates.get("draft_reply", notice.get("draft_reply"))
                if not (eff_draft or "").strip():
                    raise HTTPException(
                        status_code=422,
                        detail="Cannot approve notice without a draft reply",
                    )
                preparer_id = (
                    updates.get("draft_author_id")
                    or notice.get("draft_author_id")
                    or notice.get("created_by")
                    or notice.get("user_id")
                )
                enforce_maker_checker(current_user.id, preparer_id, label="notice draft reply")
                updates["approved_by"] = current_user.id
                updates["approved_by_name"] = current_user.name or current_user.email
                updates["approved_at"] = now
                approved_via_patch = True

            elif target_status == "SUBMITTED_RECORDED":
                # Must hold active approval (and not invalidated by a simultaneous draft edit)
                if draft_changed or not N.is_notice_approved(notice):
                    raise HTTPException(
                        status_code=422,
                        detail="Reviewer approval is required before transitioning to SUBMITTED_RECORDED",
                    )
                ref = updates.get("final_response_ref") or notice.get("final_response_ref")
                if not (ref or "").strip():
                    raise HTTPException(
                        status_code=422,
                        detail="final_response_ref is required when recording manual submission",
                    )
                updates["submitted_at"] = body.get("submitted_at") or notice.get("submitted_at") or now
                updates["submitted_by"] = current_user.id
                updates["submission_mode"] = "MANUAL_PRACTITIONER_RECORDED"
                updates["submission_disclaimer"] = N.MANUAL_SUBMISSION_DISCLAIMER

            updates["status"] = target_status
            status_changed = True
    elif draft_changed and old_status == "APPROVED_TO_SUBMIT":
        updates["status"] = "DRAFT_READY"
        status_changed = True

    if not updates:
        names = await _clients_name_map(db, [notice])
        return N.serialize_notice(notice, client_name=names.get(str(notice.get("client_id") or "")))

    updates["updated_at"] = now
    updates["user_id"] = current_user.id
    await db.notices.update_one(
        {"_id": notice["_id"], "organization_id": _org_match(ctx.organization_id)},
        {"$set": updates},
    )
    updated = await db.notices.find_one({"_id": notice["_id"]})

    await _record_activity(
        db,
        organization_id=ctx.organization_id,
        notice_id=notice_id,
        actor=current_user,
        actor_role=ctx.role,
        action="NOTICE_UPDATED" if not status_changed else "NOTICE_STATUS_CHANGED",
        notes=body.get("notes") or (
            f"Status changed from {old_status} to {updates.get('status')}"
            if status_changed
            else "Notice details updated"
        ),
        meta={
            "changed_fields": sorted(k for k in updates.keys() if k not in ("updated_at", "user_id")),
            "old_status": old_status,
            "new_status": updates.get("status", old_status),
        },
    )

    if approved_via_patch:
        await log_event(
            "NOTICE_DRAFT_APPROVED",
            user_id=current_user.id,
            organization_id=ctx.organization_id,
            obj=f"notice:{notice_id}",
            meta={"draft_version": updated.get("draft_version", 1)},
            request_id=_rid(request),
        )
    if status_changed:
        await log_event(
            "NOTICE_STATUS_CHANGED",
            user_id=current_user.id,
            organization_id=ctx.organization_id,
            obj=f"notice:{notice_id}",
            meta={"old_status": old_status, "new_status": updates["status"]},
            request_id=_rid(request),
        )

    names = await _clients_name_map(db, [updated])
    return N.serialize_notice(updated, client_name=names.get(str(updated.get("client_id") or "")))


# ---------------------------------------------------------------------------
# 3. Draft Reply, Reviewer Approval Gate & Manual Portal Response Recording
# ---------------------------------------------------------------------------

@router.post("/{notice_id}/draft")
async def save_notice_draft(
    notice_id: str,
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:write")),
    current_user: User = Depends(get_current_active_user),
):
    draft_reply = str(body.get("draft_reply") or "").strip()
    if not draft_reply:
        raise HTTPException(status_code=422, detail="draft_reply is required and cannot be empty")

    db = await get_database()
    notice = await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)

    old_status = notice.get("status", "NEW")
    if old_status == "CLOSED":
        raise HTTPException(status_code=422, detail="Reopen closed notice before editing draft reply")

    submit_for_approval = bool(body.get("submit_for_approval"))
    requested_status = body.get("status")
    if requested_status:
        try:
            target_status = N.normalize_status(requested_status)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        if target_status not in ("DRAFT_READY", "PENDING_APPROVAL"):
            raise HTTPException(
                status_code=422,
                detail="Draft endpoint only transitions to DRAFT_READY or PENDING_APPROVAL",
            )
    else:
        target_status = "PENDING_APPROVAL" if submit_for_approval else "DRAFT_READY"

    now = datetime.now(timezone.utc)
    new_version = int(notice.get("draft_version") or 0) + 1
    updates: dict[str, Any] = {
        "draft_reply": draft_reply,
        "draft_version": new_version,
        "draft_author_id": current_user.id,
        "draft_author_name": current_user.name or current_user.email,
        "draft_updated_at": now,
        "status": target_status,
        # Clear any prior approval because a new draft version requires fresh review
        "approved_by": None,
        "approved_by_name": None,
        "approved_at": None,
        "approval_notes": None,
        "updated_at": now,
        "user_id": current_user.id,
    }
    if "supporting_doc_ids" in body:
        try:
            updates["supporting_doc_ids"] = N._clean_doc_ids(body["supporting_doc_ids"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    await db.notices.update_one(
        {"_id": notice["_id"], "organization_id": _org_match(ctx.organization_id)},
        {"$set": updates},
    )
    updated = await db.notices.find_one({"_id": notice["_id"]})

    await _record_activity(
        db,
        organization_id=ctx.organization_id,
        notice_id=notice_id,
        actor=current_user,
        actor_role=ctx.role,
        action="DRAFT_SAVED",
        notes=f"Draft reply v{new_version} saved ({target_status})",
        meta={"draft_version": new_version, "old_status": old_status, "new_status": target_status},
    )
    if target_status != old_status:
        await log_event(
            "NOTICE_STATUS_CHANGED",
            user_id=current_user.id,
            organization_id=ctx.organization_id,
            obj=f"notice:{notice_id}",
            meta={"old_status": old_status, "new_status": target_status, "draft_version": new_version},
            request_id=_rid(request),
        )

    names = await _clients_name_map(db, [updated])
    return N.serialize_notice(updated, client_name=names.get(str(updated.get("client_id") or "")))


@router.post("/{notice_id}/approve")
async def approve_notice_draft(
    notice_id: str,
    request: Request,
    body: Optional[dict[str, Any]] = None,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:approve")),
    current_user: User = Depends(get_current_active_user),
):
    body = body or {}
    db = await get_database()
    notice = await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)

    if not (notice.get("draft_reply") or "").strip():
        raise HTTPException(
            status_code=422,
            detail="Cannot approve notice: draft_reply must be prepared before approval",
        )

    old_status = notice.get("status", "NEW")
    if old_status == "CLOSED":
        raise HTTPException(status_code=422, detail="Cannot approve a closed notice")

    preparer_id = (
        notice.get("draft_author_id")
        or notice.get("created_by")
        or notice.get("user_id")
    )
    enforce_maker_checker(current_user.id, preparer_id, label="notice draft reply")

    now = datetime.now(timezone.utc)
    notes = str(body.get("notes") or "").strip() or "Draft reply reviewed and approved for manual submission."
    updates = {
        "status": "APPROVED_TO_SUBMIT",
        "approved_by": current_user.id,
        "approved_by_name": current_user.name or current_user.email,
        "approved_at": now,
        "approval_notes": notes,
        "updated_at": now,
        "user_id": current_user.id,
    }
    await db.notices.update_one(
        {"_id": notice["_id"], "organization_id": _org_match(ctx.organization_id)},
        {"$set": updates},
    )
    updated = await db.notices.find_one({"_id": notice["_id"]})

    await _record_activity(
        db,
        organization_id=ctx.organization_id,
        notice_id=notice_id,
        actor=current_user,
        actor_role=ctx.role,
        action="DRAFT_APPROVED",
        notes=notes,
        meta={
            "draft_version": updated.get("draft_version", 1),
            "preparer_id": str(preparer_id) if preparer_id is not None else None,
            "old_status": old_status,
            "new_status": "APPROVED_TO_SUBMIT",
        },
    )
    await log_event(
        "NOTICE_DRAFT_APPROVED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"notice:{notice_id}",
        meta={
            "draft_version": updated.get("draft_version", 1),
            "preparer_id": str(preparer_id) if preparer_id is not None else None,
        },
        request_id=_rid(request),
    )
    await log_event(
        "NOTICE_STATUS_CHANGED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"notice:{notice_id}",
        meta={"old_status": old_status, "new_status": "APPROVED_TO_SUBMIT"},
        request_id=_rid(request),
    )

    names = await _clients_name_map(db, [updated])
    return N.serialize_notice(updated, client_name=names.get(str(updated.get("client_id") or "")))


@router.post("/{notice_id}/record-response")
async def record_manual_response(
    notice_id: str,
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:write")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    notice = await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)

    old_status = notice.get("status", "NEW")
    if not N.is_notice_approved(notice) or old_status not in ("APPROVED_TO_SUBMIT", "HEARING_SCHEDULED"):
        raise HTTPException(
            status_code=422,
            detail="Reviewer approval is required before recording a final portal submission response.",
        )

    final_ref = str(body.get("final_response_ref") or "").strip()
    if not final_ref:
        raise HTTPException(
            status_code=422,
            detail="final_response_ref (acknowledgement / ARN / portal reference) is required",
        )

    raw_submitted_at = body.get("submitted_at")
    if raw_submitted_at:
        try:
            submitted_at: Any = N.parse_iso_date(raw_submitted_at, "submitted_at")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    else:
        submitted_at = datetime.now(timezone.utc)

    now = datetime.now(timezone.utc)
    notes = str(body.get("notes") or "").strip() or (
        f"Manual portal submission recorded with reference {final_ref}. {N.MANUAL_SUBMISSION_DISCLAIMER}"
    )

    updates = {
        "status": "SUBMITTED_RECORDED",
        "final_response_ref": final_ref,
        "submitted_at": submitted_at,
        "submitted_by": current_user.id,
        "submitted_by_name": current_user.name or current_user.email,
        "submission_mode": "MANUAL_PRACTITIONER_RECORDED",
        "submission_disclaimer": N.MANUAL_SUBMISSION_DISCLAIMER,
        "updated_at": now,
        "user_id": current_user.id,
    }
    await db.notices.update_one(
        {"_id": notice["_id"], "organization_id": _org_match(ctx.organization_id)},
        {"$set": updates},
    )
    updated = await db.notices.find_one({"_id": notice["_id"]})

    await _record_activity(
        db,
        organization_id=ctx.organization_id,
        notice_id=notice_id,
        actor=current_user,
        actor_role=ctx.role,
        action="RESPONSE_RECORDED",
        notes=notes,
        meta={
            "final_response_ref": final_ref,
            "submission_mode": "MANUAL_PRACTITIONER_RECORDED",
            "old_status": old_status,
            "new_status": "SUBMITTED_RECORDED",
        },
    )
    await log_event(
        "NOTICE_STATUS_CHANGED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"notice:{notice_id}",
        meta={
            "old_status": old_status,
            "new_status": "SUBMITTED_RECORDED",
            "final_response_ref": final_ref,
            "submission_mode": "MANUAL_PRACTITIONER_RECORDED",
        },
        request_id=_rid(request),
    )

    names = await _clients_name_map(db, [updated])
    return N.serialize_notice(updated, client_name=names.get(str(updated.get("client_id") or "")))


# ---------------------------------------------------------------------------
# 4. Internal Comments & Activity Trail
# ---------------------------------------------------------------------------

@router.post("/{notice_id}/comments")
async def add_notice_comment(
    notice_id: str,
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:write")),
    current_user: User = Depends(get_current_active_user),
):
    text = str(body.get("body") or body.get("comment") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Comment body is required")

    db = await get_database()
    notice = await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)

    now = datetime.now(timezone.utc)
    comment_obj = {
        "id": str(ObjectId()),
        "author_id": str(current_user.id),
        "author_name": current_user.name or current_user.email,
        "author_role": ctx.role,
        "body": text,
        "created_at": now.isoformat(),
    }

    await db.notices.update_one(
        {"_id": notice["_id"], "organization_id": _org_match(ctx.organization_id)},
        {
            "$push": {"comments": comment_obj},
            "$set": {"updated_at": now, "user_id": current_user.id},
        },
    )

    await _record_activity(
        db,
        organization_id=ctx.organization_id,
        notice_id=notice_id,
        actor=current_user,
        actor_role=ctx.role,
        action="COMMENT_ADDED",
        notes=text[:300],
        meta={"comment_id": comment_obj["id"]},
    )

    return comment_obj


@router.get("/{notice_id}/activities")
async def list_notice_activities(
    notice_id: str,
    request: Request,
    _plan: dict = Depends(_require_notices_plan),
    ctx: TenantContext = Depends(require_permission("notices:read")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    await _load_notice_or_404(db, notice_id, ctx, request=request, email=current_user.email)
    rows = await db.notice_activities.find(
        {"notice_id": str(notice_id), "organization_id": _org_match(ctx.organization_id)}
    ).sort("created_at", -1).to_list(None)
    return [_serialize_activity(r) for r in rows]
