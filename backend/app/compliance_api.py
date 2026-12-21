"""Compliance Automation & Versioned Rules Registry API.

Mounts under `/api/practice/compliance/*`.
Every endpoint enforces RBAC (`require_permission`) + SaaS Plan Gating
(`require_plan_feature("compliance_calendar")`), tenant/client ACL isolation,
and immutable audit logging for rule approvals, task generation, and evidence attachment.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request

from app import compliance as COMP
from app import practice as P
from app.audit import log_event
from app.auth import get_current_active_user
from app.commerce import require_plan_feature
from app.database import get_database
from app.models import User
from app.rbac import (
    TenantContext,
    check_client_access,
    record_access_log,
    require_permission,
)
from app.tax_periods import current_fy
from app.validation import parse_object_id

router = APIRouter(prefix="/api/practice/compliance", tags=["Compliance Automation"])

_TERMINAL_OR_DONE_STATUSES = {"COMPLETED", "APPROVED", "CANCELLED"}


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


def _require_rule_admin_permission():
    """Require `firm:manage_rbac` OR `reviews:approve`."""
    from app.rbac import get_tenant_context

    async def _dep(
        request: Request,
        ctx: TenantContext = Depends(get_tenant_context),
        current_user: User = Depends(get_current_active_user),
    ) -> TenantContext:
        if ctx.has_permission("firm:manage_rbac") or ctx.has_permission("reviews:approve"):
            return ctx
        db = await get_database()
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=current_user.email,
            event="ACCESS_DENIED",
            request=request,
            meta={
                "permission": "firm:manage_rbac|reviews:approve",
                "role": ctx.role,
                "path": str(request.url.path),
            },
        )
        await log_event(
            "ACCESS_DENIED",
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            obj=str(request.url.path),
            meta={"permission": "firm:manage_rbac|reviews:approve", "role": ctx.role},
            request_id=_rid(request),
        )
        raise HTTPException(
            status_code=403,
            detail="Forbidden: requires 'firm:manage_rbac' or 'reviews:approve' permission",
        )

    return _dep


# ---------------------------------------------------------------------------
# 1. Versioned Compliance Rules Registry
# ---------------------------------------------------------------------------

@router.get("/rules")
async def list_compliance_rules(
    domain: Optional[str] = None,
    validation_status: Optional[str] = None,
    rule_code: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:read")),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    db = await get_database()
    await COMP.seed_compliance_rules(db)

    query: dict[str, Any] = {}
    if domain:
        query["domain"] = domain.strip().upper()
    if validation_status:
        query["validation_status"] = validation_status.strip().upper()
    if rule_code:
        query["rule_code"] = rule_code.strip().upper()

    rows = await db.compliance_rules.find(query).sort(
        [("domain", 1), ("rule_code", 1), ("version", -1)]
    ).to_list(None)
    return {
        "rules": [_serialize(r) for r in rows],
        "count": len(rows),
        "domains": list(COMP.COMPLIANCE_DOMAINS),
    }


@router.post("/rules")
async def create_compliance_rule(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(_require_rule_admin_permission()),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    try:
        validated = COMP.validate_rule_payload(body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    db = await get_database()
    await COMP.seed_compliance_rules(db)

    existing_versions = await db.compliance_rules.find(
        {"rule_code": validated["rule_code"]}
    ).sort("version", -1).limit(1).to_list(1)
    next_version = (int(existing_versions[0].get("version", 0)) + 1) if existing_versions else 1
    requested_version = body.get("version")
    version = int(requested_version) if requested_version is not None else next_version

    if existing_versions and version <= int(existing_versions[0].get("version", 0)):
        dup = await db.compliance_rules.find_one(
            {"rule_code": validated["rule_code"], "version": version}
        )
        if dup is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Rule {validated['rule_code']} version {version} already exists",
            )

    now = datetime.now(timezone.utc)
    rule_doc = {
        **validated,
        "version": version,
        "organization_id": ctx.organization_id,
        "user_id": current_user.id,
        "created_by": current_user.email,
        "approved_by": None,
        "approved_at": None,
        "created_at": now,
        "updated_at": now,
    }
    rule_doc["checksum"] = COMP.compute_rule_checksum(rule_doc)

    res = await db.compliance_rules.insert_one(rule_doc)
    rule_doc["_id"] = res.inserted_id

    await log_event(
        "COMPLIANCE_RULE_CREATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"compliance_rule:{res.inserted_id}",
        meta={
            "rule_code": rule_doc["rule_code"],
            "version": version,
            "checksum": rule_doc["checksum"],
            "validation_status": rule_doc["validation_status"],
        },
        request_id=_rid(request),
    )
    return {"message": "Compliance rule draft created", "rule": _serialize(rule_doc)}


@router.post("/rules/{rule_id}/approve")
async def approve_compliance_rule(
    rule_id: str,
    request: Request,
    body: Optional[dict] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(_require_rule_admin_permission()),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    oid = parse_object_id(rule_id, "compliance_rule")
    db = await get_database()
    rule = await db.compliance_rules.find_one({"_id": oid})
    if not rule:
        raise HTTPException(status_code=404, detail="Compliance rule not found")

    target_status = ((body or {}).get("status") or "ACTIVE").strip().upper()
    if target_status not in ("APPROVED", "ACTIVE"):
        raise HTTPException(
            status_code=422,
            detail="status must be 'APPROVED' or 'ACTIVE'",
        )

    now = datetime.now(timezone.utc)
    checksum = COMP.compute_rule_checksum(rule)
    await db.compliance_rules.update_one(
        {"_id": oid},
        {
            "$set": {
                "validation_status": target_status,
                "approved_by": current_user.email,
                "approved_by_user_id": str(current_user.id),
                "approved_at": now,
                "updated_at": now,
                "checksum": checksum,
            }
        },
    )
    updated = await db.compliance_rules.find_one({"_id": oid})

    await log_event(
        "COMPLIANCE_RULE_APPROVED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"compliance_rule:{rule_id}",
        meta={
            "rule_code": rule["rule_code"],
            "version": rule["version"],
            "validation_status": target_status,
            "checksum": checksum,
        },
        request_id=_rid(request),
    )
    return {"message": f"Compliance rule marked {target_status}", "rule": _serialize(updated)}


# ---------------------------------------------------------------------------
# 2. Configurable Compliance Task Generator
# ---------------------------------------------------------------------------

@router.post("/generate")
async def generate_compliance_calendar_tasks(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:write")),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    db = await get_database()
    client_id = (body.get("client_id") or "").strip() or None
    financial_year = (body.get("financial_year") or current_fy()).strip()
    tax_period = (body.get("tax_period") or "").strip() or None

    if client_id:
        parse_object_id(client_id, "client")
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)

    allowed_client_ids = None if ctx.is_firm_wide() else list(ctx.assigned_client_ids)

    try:
        result = await COMP.generate_compliance_tasks(
            db,
            ctx.organization_id,
            client_id,
            financial_year,
            tax_period,
            current_user.id,
            allowed_client_ids=allowed_client_ids,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    await log_event(
        "COMPLIANCE_TASKS_GENERATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"client:{client_id}" if client_id else "org:all_clients",
        meta={
            "financial_year": financial_year,
            "tax_period": tax_period or "ANNUAL",
            "created_count": result["created_count"],
            "skipped_existing": result["skipped_existing"],
        },
        request_id=_rid(request),
    )

    return {
        "message": (
            f"Generated {result['created_count']} compliance task(s) "
            f"({result['skipped_existing']} existing skipped)"
        ),
        "financial_year": result["financial_year"],
        "tax_period": result["tax_period"],
        "clients_evaluated": result["clients_evaluated"],
        "created_count": result["created_count"],
        "skipped_existing": result["skipped_existing"],
        "tasks": [_serialize(t) for t in result["tasks"]],
    }


# ---------------------------------------------------------------------------
# 3. Compliance Calendar Query & Filters
# ---------------------------------------------------------------------------

@router.get("/calendar")
async def get_compliance_calendar(
    client_id: Optional[str] = None,
    domain: Optional[str] = None,
    financial_year: Optional[str] = None,
    tax_period: Optional[str] = None,
    status: Optional[str] = None,
    due_window: Optional[str] = None,
    request: Request = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:read")),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    db = await get_database()
    await COMP.seed_compliance_rules(db)

    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)

    org_match = {"$in": [ctx.organization_id, str(ctx.organization_id)]}
    query: dict[str, Any] = {
        "organization_id": org_match,
        "$or": [
            {"rule_code": {"$exists": True}},
            {"compliance_type": {"$in": list(COMP.COMPLIANCE_DOMAINS)}},
        ],
    }

    if client_id:
        query["client_id"] = client_id
    elif not ctx.is_firm_wide():
        query["client_id"] = {"$in": list(ctx.assigned_client_ids)}

    if domain:
        query["compliance_type"] = domain.strip().upper()
    if financial_year:
        query["financial_year"] = financial_year.strip()
    if tax_period and tax_period.strip().upper() != "ALL":
        tp = tax_period.strip()
        query["$and"] = query.get("$and", []) + [
            {"$or": [{"tax_period": tp}, {"period": tp}]}
        ]
    if status:
        query["status"] = status.strip().upper()

    rows = await db.tasks.find(query).sort("due_date", 1).to_list(None)
    today_iso = date.today().isoformat()
    upcoming_15d = (date.today() + timedelta(days=15)).isoformat()

    items = []
    overdue_count = 0
    upcoming_count = 0
    due_soon_count = 0
    completed_count = 0

    for row in rows:
        item = _serialize(row)
        due = str(item.get("due_date") or "")
        st = str(item.get("status") or "NOT_STARTED").upper()
        is_done = st in _TERMINAL_OR_DONE_STATUSES
        is_overdue = bool(due) and due < today_iso and not is_done
        is_upcoming = bool(due) and due >= today_iso and not is_done

        if is_overdue:
            overdue_count += 1
        if is_upcoming:
            upcoming_count += 1
            if due <= upcoming_15d:
                due_soon_count += 1
        if is_done and st != "CANCELLED":
            completed_count += 1

        item["is_overdue"] = is_overdue
        item["is_upcoming"] = is_upcoming

        if due_window == "overdue" and not is_overdue:
            continue
        if due_window == "upcoming" and not is_upcoming:
            continue
        items.append(item)

    return {
        "items": items,
        "summary": {
            "total": len(items),
            "overdue": overdue_count,
            "upcoming": upcoming_count,
            "due_within_15_days": due_soon_count,
            "completed": completed_count,
            "open": max(len(rows) - completed_count, 0),
        },
        "filters": {
            "client_id": client_id,
            "domain": domain,
            "financial_year": financial_year,
            "tax_period": tax_period,
            "status": status,
            "due_window": due_window,
        },
    }


# ---------------------------------------------------------------------------
# 4. Completion Evidence & Required Documents Attachment
# ---------------------------------------------------------------------------

@router.patch("/items/{task_id}/evidence")
async def attach_compliance_evidence(
    task_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:write")),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    oid = parse_object_id(task_id, "task")
    db = await get_database()
    task = await db.tasks.find_one({"_id": oid})
    if not task:
        raise HTTPException(status_code=404, detail="Compliance task not found")

    if task.get("organization_id") and str(task["organization_id"]) != ctx.organization_id_str:
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization task access")

    if task.get("client_id"):
        await check_client_access(db, ctx, str(task["client_id"]), request=request, email=current_user.email)

    now = datetime.now(timezone.utc)
    existing_evidence = dict(task.get("completion_evidence") or {})
    ack_ref = body.get("ack_reference")
    filing_date = body.get("filing_date")
    notes = body.get("notes")
    attachments = body.get("attachments")

    if ack_ref is not None:
        existing_evidence["ack_reference"] = str(ack_ref).strip() or None
    if filing_date is not None:
        existing_evidence["filing_date"] = str(filing_date).strip() or None
    if notes is not None:
        existing_evidence["notes"] = str(notes).strip()
    if isinstance(attachments, list):
        existing_list = list(existing_evidence.get("attachments") or [])
        for att in attachments:
            if isinstance(att, dict):
                existing_list.append({
                    "document_id": att.get("document_id"),
                    "filename": att.get("filename") or att.get("label") or "evidence",
                    "attached_at": now.isoformat(),
                    "attached_by": current_user.email,
                })
            elif isinstance(att, str) and att.strip():
                existing_list.append({
                    "document_id": None,
                    "filename": att.strip(),
                    "attached_at": now.isoformat(),
                    "attached_by": current_user.email,
                })
        existing_evidence["attachments"] = existing_list

    existing_evidence["submitted_by"] = current_user.email
    existing_evidence["submitted_at"] = now.isoformat()

    # Update required_documents checklist if provided
    req_docs = list(task.get("required_documents") or [])
    if isinstance(body.get("required_documents"), list):
        incoming_map = {}
        for d in body["required_documents"]:
            if isinstance(d, dict) and d.get("name"):
                incoming_map[d["name"]] = d
            elif isinstance(d, str):
                incoming_map[d] = {"name": d, "attached": True}
        updated_docs = []
        seen = set()
        for orig in req_docs:
            name = orig["name"] if isinstance(orig, dict) else str(orig)
            seen.add(name)
            if name in incoming_map:
                inc = incoming_map[name]
                attached = bool(inc.get("attached", True))
                updated_docs.append({
                    "name": name,
                    "attached": attached,
                    "document_id": inc.get("document_id") or (orig.get("document_id") if isinstance(orig, dict) else None),
                    "uploaded_at": now.isoformat() if attached else None,
                })
            else:
                updated_docs.append(orig if isinstance(orig, dict) else {"name": name, "attached": False})
        for name, inc in incoming_map.items():
            if name not in seen:
                updated_docs.append({
                    "name": name,
                    "attached": bool(inc.get("attached", True)),
                    "document_id": inc.get("document_id"),
                    "uploaded_at": now.isoformat(),
                })
        req_docs = updated_docs

    new_status = task.get("status", "NOT_STARTED")
    requested_status = body.get("status")
    if body.get("mark_completed"):
        new_status = "COMPLETED"
    elif requested_status:
        req_st = str(requested_status).strip().upper()
        if req_st not in P.TASK_STATUSES:
            raise HTTPException(status_code=422, detail=f"Invalid task status: {req_st}")
        if req_st == "APPROVED" and not (ctx.has_permission("reviews:approve")):
            raise HTTPException(status_code=403, detail="Role lacks reviews:approve permission")
        new_status = req_st
    elif existing_evidence.get("ack_reference") and new_status == "NOT_STARTED":
        new_status = "IN_PROGRESS"

    history_entry = {
        "status": new_status,
        "changed_at": now.isoformat(),
        "changed_by": current_user.email,
        "notes": f"Evidence attached (Ack: {existing_evidence.get('ack_reference') or 'N/A'})",
    }

    await db.tasks.update_one(
        {"_id": oid},
        {
            "$set": {
                "completion_evidence": existing_evidence,
                "required_documents": req_docs,
                "status": new_status,
                "updated_at": now,
            },
            "$push": {"history": history_entry},
        },
    )
    updated = await db.tasks.find_one({"_id": oid})

    await log_event(
        "COMPLIANCE_EVIDENCE_ATTACHED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"task:{task_id}",
        meta={
            "ack_reference": existing_evidence.get("ack_reference"),
            "filing_date": existing_evidence.get("filing_date"),
            "status": new_status,
        },
        request_id=_rid(request),
    )
    return {"message": "Compliance evidence saved", "task": _serialize(updated)}


@router.post("/items/{task_id}/remind")
async def record_compliance_reminder(
    task_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:write")),
    _plan: dict = Depends(require_plan_feature("compliance_calendar")),
):
    """Record a mock/in-app compliance reminder into `reminder_history` without external sends."""
    oid = parse_object_id(task_id, "task")
    db = await get_database()
    task = await db.tasks.find_one({"_id": oid})
    if not task:
        raise HTTPException(status_code=404, detail="Compliance task not found")
    if task.get("organization_id") and str(task["organization_id"]) != ctx.organization_id_str:
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization task access")
    if task.get("client_id"):
        await check_client_access(db, ctx, str(task["client_id"]), request=request, email=current_user.email)

    now = datetime.now(timezone.utc)
    entry = {
        "channel": (body.get("channel") or "in_app").strip().lower(),
        "recipient": (body.get("recipient") or task.get("client_name") or "Client").strip(),
        "message": (body.get("message") or f"Reminder: {task.get('title')} due on {task.get('due_date')}").strip(),
        "status": "RECORDED_MOCK",
        "sent_by": current_user.email,
        "sent_at": now.isoformat(),
    }
    await db.tasks.update_one(
        {"_id": oid},
        {"$push": {"reminder_history": entry}, "$set": {"updated_at": now}},
    )
    updated = await db.tasks.find_one({"_id": oid})
    return {"message": "Reminder recorded", "reminder": entry, "task": _serialize(updated)}
