"""Client Communication & Notification Engine API Router (Phase 7).

Mounts under `/api/practice/comms/*` via `main.py` (M7 integration).
Enforces:
- SaaS plan gating (`notifications` feature via `commerce.require_plan_feature`)
- Granular RBAC (`require_permission`) & Client-level ACL (`check_client_access`)
- Consent & opt-out verification (`db.communication_preferences`)
- Zero-cost mock email & WhatsApp delivery logging (`db.communication_logs`)
- Immutable audit events (`db.audit_events`)
"""
from __future__ import annotations

from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request

from app import commerce
from app import comms as C
from app.audit import log_event
from app.auth import get_current_active_user
from app.database import get_database
from app.models import User
from app.pagination import paginate
from app.rbac import (
    TenantContext,
    check_client_access,
    get_tenant_context,
    record_access_log,
    require_permission,
)
from app.validation import parse_object_id

router = APIRouter(prefix="/api/practice/comms", tags=["Client Communications"])


def _rid(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


async def _require_comms_plan(
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    current_user: User = Depends(get_current_active_user),
):
    """Gate all communication routes behind `commerce.require_plan_feature('notifications')`."""
    request.state.organization_id = ctx.organization_id
    dep = commerce.require_plan_feature("notifications")
    return await dep(request=request, current_user=current_user)


def _org_match(organization_id: Any) -> dict[str, Any]:
    raw_str = str(organization_id)
    vals: list[Any] = [raw_str]
    if ObjectId.is_valid(raw_str):
        vals.append(ObjectId(raw_str))
    return {"$in": vals}


def _allowed_clients_set(ctx: TenantContext) -> Optional[set[str]]:
    if ctx.is_firm_wide():
        return None
    allowed = set(ctx.assigned_client_ids)
    if ctx.client_user_client_id:
        allowed.add(ctx.client_user_client_id)
    return allowed


async def _resolve_client_or_404(
    db,
    client_id: str,
    ctx: TenantContext,
    *,
    request: Request,
    email: Optional[str],
) -> dict[str, Any]:
    cid = str(client_id or "").strip()
    if not cid:
        raise HTTPException(status_code=422, detail="client_id is required")

    client_doc = None
    if ObjectId.is_valid(cid):
        client_doc = await db.clients.find_one({"_id": ObjectId(cid)})
    else:
        client_doc = await db.clients.find_one({"_id": cid})

    if not client_doc:
        raise HTTPException(status_code=404, detail="Client not found")

    if client_doc.get("organization_id") is not None and str(client_doc["organization_id"]) != ctx.organization_id_str:
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=email,
            event="ACCESS_DENIED",
            request=request,
            meta={"client_id": cid, "reason": "cross_tenant"},
        )
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization client access")

    await check_client_access(db, ctx, cid, request=request, email=email)
    return client_doc


# ---------------------------------------------------------------------------
# 1. Templates
# ---------------------------------------------------------------------------

@router.get("/templates")
async def get_templates(
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    return {
        "mode": "mock",
        "banner": C.MOCK_MODE_BANNER,
        "channels": list(C.CHANNELS),
        "templates": C.list_templates(),
    }


# ---------------------------------------------------------------------------
# 2. Send Communication & Notice Reminder Dispatch
# ---------------------------------------------------------------------------

@router.post("/send", status_code=201)
async def send_message(
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("comms:send")),
    current_user: User = Depends(get_current_active_user),
):
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Request body must be a JSON object")

    db = await get_database()
    client_id = str(body.get("client_id") or "").strip()
    client_doc = await _resolve_client_or_404(
        db, client_id, ctx, request=request, email=current_user.email
    )

    channel = str(body.get("channel") or "email").strip().lower()
    raw_recipient = body.get("recipient")
    if not raw_recipient:
        raw_recipient = client_doc.get("email") if channel == "email" else (
            client_doc.get("phone") or client_doc.get("contact")
        )
    if not raw_recipient:
        raise HTTPException(status_code=422, detail=f"recipient is required for channel '{channel}'")

    try:
        log_entry = await C.send_communication(
            db,
            organization_id=ctx.organization_id,
            client_id=client_id,
            client_name=client_doc.get("name") or "",
            user_id=current_user.id,
            channel=channel,
            recipient=str(raw_recipient),
            template_key=body.get("template_key"),
            subject=body.get("subject"),
            body=body.get("body"),
            context=body.get("context") if isinstance(body.get("context"), dict) else None,
            related_entity=body.get("related_entity") if isinstance(body.get("related_entity"), dict) else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    action = "COMMS_OPTED_OUT" if log_entry["status"] == "OPTED_OUT" else "COMMS_SENT"
    await log_event(
        action,
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"comm_log:{log_entry['id']}",
        meta={
            "client_id": client_id,
            "channel": log_entry["channel"],
            "template_key": log_entry.get("template_key"),
            "status": log_entry["status"],
        },
        request_id=_rid(request),
    )
    return log_entry


@router.post("/dispatch-notice-reminders")
async def dispatch_notice_reminders_endpoint(
    request: Request,
    body: Optional[dict[str, Any]] = None,
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("comms:send")),
    current_user: User = Depends(get_current_active_user),
):
    payload = body or {}
    within_days = int(payload.get("within_days") if payload.get("within_days") is not None else 7)
    channel = str(payload.get("channel") or "email").strip().lower()
    client_id = str(payload.get("client_id") or "").strip() or None

    db = await get_database()
    if client_id:
        await _resolve_client_or_404(db, client_id, ctx, request=request, email=current_user.email)

    allowed_clients = _allowed_clients_set(ctx)
    try:
        summary = await C.dispatch_notice_reminders(
            db,
            organization_id=ctx.organization_id,
            user_id=current_user.id,
            within_days=within_days,
            channel=channel,
            client_id=client_id,
            allowed_client_ids=allowed_clients,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    await log_event(
        "COMMS_NOTICE_REMINDERS_DISPATCHED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"org:{ctx.organization_id_str}",
        meta={
            "within_days": within_days,
            "channel": summary["channel"],
            "client_id": client_id,
            "dispatched_count": summary["dispatched_count"],
            "sent_count": summary["sent_count"],
            "opted_out_count": summary["opted_out_count"],
            "failed_count": summary["failed_count"],
        },
        request_id=_rid(request),
    )
    return summary


# ---------------------------------------------------------------------------
# 3. Retry & Communication Logs
# ---------------------------------------------------------------------------

@router.post("/logs/{log_id}/retry")
async def retry_communication_log(
    log_id: str,
    request: Request,
    body: Optional[dict[str, Any]] = None,
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("comms:send")),
    current_user: User = Depends(get_current_active_user),
):
    payload = body or {}
    db = await get_database()
    oid = parse_object_id(log_id, "communication_log")
    log_doc = await db.communication_logs.find_one({"_id": oid})
    if not log_doc:
        raise HTTPException(status_code=404, detail="Communication log not found")

    if log_doc.get("organization_id") is not None and str(log_doc["organization_id"]) != ctx.organization_id_str:
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=current_user.email,
            event="ACCESS_DENIED",
            request=request,
            meta={"log_id": log_id, "reason": "cross_tenant"},
        )
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization communication log access")

    if log_doc.get("client_id"):
        await check_client_access(
            db, ctx, str(log_doc["client_id"]), request=request, email=current_user.email
        )

    override_recipient = payload.get("override_recipient")
    if override_recipient is not None:
        override_recipient = str(override_recipient).strip()

    try:
        updated = await C.retry_communication(
            db,
            organization_id=ctx.organization_id,
            log_doc=log_doc,
            user_id=current_user.id,
            override_recipient=override_recipient,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    await log_event(
        "COMMS_RETRIED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"comm_log:{log_id}",
        meta={
            "client_id": updated.get("client_id"),
            "status": updated.get("status"),
            "attempts": updated.get("attempts"),
            "override_recipient_used": bool(override_recipient),
        },
        request_id=_rid(request),
    )
    return updated


@router.get("/logs")
async def list_communication_logs(
    request: Request,
    client_id: Optional[str] = None,
    channel: Optional[str] = None,
    status: Optional[str] = None,
    skip: Optional[int] = None,
    limit: Optional[int] = None,
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("clients:read")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    q: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}

    if client_id:
        await _resolve_client_or_404(db, client_id, ctx, request=request, email=current_user.email)
        q["client_id"] = str(client_id)
    else:
        allowed = _allowed_clients_set(ctx)
        if allowed is not None:
            q["client_id"] = {"$in": list(allowed)}

    if channel:
        try:
            q["channel"] = C.normalize_channel(channel)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    if status:
        st = str(status).strip().upper()
        if st not in C.LOG_STATUSES:
            raise HTTPException(status_code=422, detail=f"Unsupported status '{status}'")
        q["status"] = st

    rows = await db.communication_logs.find(q).sort("created_at", -1).to_list(None)
    paged = paginate(rows, skip, limit)
    return [C.serialize_comms_doc(r) for r in paged]


# ---------------------------------------------------------------------------
# 4. Consent & Opt-Out Preferences
# ---------------------------------------------------------------------------

@router.get("/preferences/{client_id}")
async def get_client_preferences(
    client_id: str,
    request: Request,
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("clients:read")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    await _resolve_client_or_404(db, client_id, ctx, request=request, email=current_user.email)
    return await C.get_communication_preferences(db, ctx.organization_id, client_id)


@router.put("/preferences/{client_id}")
async def update_client_preferences(
    client_id: str,
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_comms_plan),
    ctx: TenantContext = Depends(require_permission("comms:send")),
    current_user: User = Depends(get_current_active_user),
):
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Request body must be a JSON object")

    db = await get_database()
    await _resolve_client_or_404(db, client_id, ctx, request=request, email=current_user.email)

    try:
        updated = await C.update_communication_preferences(
            db,
            organization_id=ctx.organization_id,
            client_id=client_id,
            user_id=current_user.id,
            email_opt_in=body.get("email_opt_in") if "email_opt_in" in body else None,
            whatsapp_opt_in=body.get("whatsapp_opt_in") if "whatsapp_opt_in" in body else None,
            opted_out_channels=body.get("opted_out_channels") if "opted_out_channels" in body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    await log_event(
        "COMMS_PREFERENCES_UPDATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"client:{client_id}",
        meta={
            "email_opt_in": updated.get("email_opt_in"),
            "whatsapp_opt_in": updated.get("whatsapp_opt_in"),
            "opted_out_channels": updated.get("opted_out_channels"),
        },
        request_id=_rid(request),
    )
    return updated
