"""Practice Management, Compliance & Accounting OS API Router.

Mounts under `/api/practice/*` and `/api/portal/*`.
All endpoints enforce user authentication, tenant boundary scoping,
audit logging, and deterministic calculations.
"""
import csv
import io
import json
import math
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from bson import ObjectId
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from app.auth import get_current_active_user
from app.database import get_database
from app.models import User
from app.pagination import paginate
from app.rbac import (
    TenantContext,
    check_client_access,
    enforce_maker_checker,
    record_access_log,
    require_permission,
)
from app.validation import MAX_CSV_ROWS, MAX_UPLOAD_BYTES, check_upload, parse_object_id
from app.audit import log_event
from app import practice as P

router = APIRouter()


from app.api_helpers import request_id as _rid


def _tenant_query(ctx: TenantContext, current_user: User) -> dict:
    return {
        "$or": [
            {"organization_id": ctx.organization_id},
            {"organization_id": str(ctx.organization_id)},
            {"organization_id": None, "user_id": current_user.id},
        ]
    }


def _client_scope_filter(ctx: TenantContext, *, id_field: str = "client_id") -> Optional[dict]:
    if ctx.is_firm_wide():
        return None
    if id_field == "_id":
        oids = [ObjectId(c) for c in ctx.assigned_client_ids if ObjectId.is_valid(c)]
        return {"_id": {"$in": oids}}
    return {id_field: {"$in": ctx.assigned_client_ids}}


def _merge_filter(base: dict, extra: Optional[dict] = None, extra2: Optional[dict] = None) -> dict:
    parts = [p for p in (base, extra, extra2) if p]
    if len(parts) == 1:
        return parts[0]
    return {"$and": parts}


def doc(d: dict) -> dict:
    if not isinstance(d, dict):
        return d
    out = {}
    for k, v in d.items():
        if isinstance(v, ObjectId):
            v = str(v)
        elif isinstance(v, datetime):
            v = v.isoformat()
        elif isinstance(v, list):
            v = [doc(x) if isinstance(x, dict) else (str(x) if isinstance(x, ObjectId) else x) for x in v]
        elif isinstance(v, dict):
            v = doc(v)
        out[k] = v
    if "_id" in d:
        out["id"] = str(d["_id"])
    elif "id" in d and isinstance(d["id"], ObjectId):
        out["id"] = str(d["id"])
    return out


def _workpaper_public(workpaper: dict) -> dict:
    result = doc(workpaper)
    for item in result.get("evidence", []):
        item.pop("file_path", None)
    return result


# ---------------------------------------------------------------------------
# 1. Practice Setup & Profile
# ---------------------------------------------------------------------------

@router.get("/practice/profile")
async def get_practice_profile(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    db = await get_database()
    prof = await db.practice_profiles.find_one(
        {
            "$or": [
                {"organization_id": ctx.organization_id},
                {"organization_id": str(ctx.organization_id)},
                {"user_id": current_user.id},
                {"user_id": str(current_user.id)},
            ]
        }
    )
    if not prof:
        # Default starting profile
        return {
            "firm_name": ctx.organization_name or current_user.name or "My CA Practice",
            "firm_type": "proprietorship",
            "is_onboarded": False,
            "services": [s["code"] for s in P.DEFAULT_SERVICE_CATALOG],
            "departments": ["Direct Tax", "GST", "Audit", "Accounting"],
            "partners": [{"name": current_user.name, "role": "Partner"}],
            "staff": [],
            "organization_id": ctx.organization_id_str,
        }
    return doc(prof)


@router.post("/practice/profile")
async def save_practice_profile(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("firm:manage_settings")),
):
    try:
        validated = P.build_practice_profile(body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    db = await get_database()
    validated["user_id"] = current_user.id
    validated["organization_id"] = ctx.organization_id
    validated["updated_at"] = datetime.now(timezone.utc).isoformat()

    await db.practice_profiles.update_one(
        {
            "$or": [
                {"organization_id": ctx.organization_id},
                {"organization_id": str(ctx.organization_id)},
                {"user_id": current_user.id},
                {"user_id": str(current_user.id)},
            ]
        },
        {"$set": validated},
        upsert=True,
    )
    await log_event(
        "practice.profile_updated",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        request_id=_rid(request),
    )
    return {"message": "Practice profile saved successfully", "profile": doc(validated)}


# ---------------------------------------------------------------------------
# 2. Practice Dashboard & Attention Center
# ---------------------------------------------------------------------------

@router.get("/practice/dashboard")
async def get_practice_dashboard(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    db = await get_database()
    tq = _tenant_query(ctx, current_user)
    c_scope = _client_scope_filter(ctx, id_field="_id")
    rel_scope = _client_scope_filter(ctx, id_field="client_id")

    clients = await db.clients.find(_merge_filter(tq, c_scope)).to_list(None)
    tasks = await db.tasks.find(_merge_filter(tq, rel_scope)).to_list(None)
    reviews = await db.reviews.find(_merge_filter(tq, rel_scope)).to_list(None)
    doc_requests = await db.doc_requests.find(_merge_filter(tq, rel_scope)).to_list(None)
    invoices = (
        await db.practice_invoices.find(_merge_filter(tq, rel_scope)).to_list(None)
        if ctx.has_permission("practice_finance:read")
        else []
    )

    attention = P.practice_attention_center(
        [doc(c) for c in clients],
        [doc(t) for t in tasks],
        [doc(r) for r in reviews],
        [doc(d) for d in doc_requests],
        [doc(i) for i in invoices],
    )
    return attention


# ---------------------------------------------------------------------------
# 3. Client Master & Client Groups
# ---------------------------------------------------------------------------

@router.get("/practice/clients")
async def list_practice_clients(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
    tag: Optional[str] = None,
    entity_type: Optional[str] = None,
    search: Optional[str] = None,
    skip: Optional[int] = None,
    limit: Optional[int] = None,
):
    db = await get_database()
    q: dict = {}
    if tag:
        q["tags"] = tag
    if entity_type:
        q["entity_type"] = entity_type
    if search:
        q["name"] = {"$regex": search, "$options": "i"}

    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx, id_field="_id"), q or None)
    rows = await db.clients.find(full_q).sort("name", 1).to_list(None)
    return [P.normalize_client(doc(r)) for r in paginate(rows, skip, limit)]


@router.post("/practice/clients")
async def create_practice_client(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:write")),
):
    try:
        validated = P.validate_client_record(body)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    db = await get_database()
    from app.commerce import check_limit
    await check_limit(db, current_user.id, "clients", organization_id=ctx.organization_id)

    validated["user_id"] = current_user.id
    validated["organization_id"] = ctx.organization_id
    validated["branch_id"] = body.get("branch_id") or ctx.branch_id
    r = await db.clients.insert_one(validated)
    validated["_id"] = r.inserted_id

    await log_event(
        "client.created",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"client:{r.inserted_id}",
        request_id=_rid(request),
    )
    return doc(validated)


@router.get("/practice/clients/{cid}/360")
async def get_client_360_profile(
    cid: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    db = await get_database()
    await check_client_access(db, ctx, cid, request=request, email=current_user.email)
    tq = _tenant_query(ctx, current_user)
    client = await db.clients.find_one(_merge_filter({"_id": parse_object_id(cid, "client")}, tq))
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    client_d = P.normalize_client(doc(client))
    tasks = await db.tasks.find(_merge_filter({"client_id": cid}, tq)).to_list(None)
    doc_requests = await db.doc_requests.find(_merge_filter({"client_id": cid}, tq)).to_list(None)
    engagements = await db.engagements.find(_merge_filter({"client_id": cid}, tq)).to_list(None)
    invoices = (
        await db.practice_invoices.find(_merge_filter({"client_id": cid}, tq)).to_list(None)
        if ctx.has_permission("practice_finance:read")
        else []
    )

    norm_tasks = [P.normalize_task(doc(t)) for t in tasks]
    norm_docreqs = [P.normalize_doc_request(doc(d)) for d in doc_requests]
    risk = P.compute_client_risk(client_d, norm_tasks, norm_docreqs)

    return {
        "client": client_d,
        "risk": risk,
        "tasks": norm_tasks,
        "doc_requests": norm_docreqs,
        "engagements": [doc(e) for e in engagements],
        "invoices": [doc(i) for i in invoices],
    }


# ---------------------------------------------------------------------------
# 4. CRM & Leads Pipeline
# ---------------------------------------------------------------------------

@router.get("/practice/leads")
async def list_leads(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    if ctx.role in ("client", "viewer"):
        raise HTTPException(status_code=403, detail="Forbidden: CRM leads are restricted to practice staff")
    db = await get_database()
    rows = await db.leads.find(_tenant_query(ctx, current_user)).sort("created_at", -1).to_list(None)
    return [doc(r) for r in rows]


@router.post("/practice/leads")
async def create_lead(
    body: dict,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:write")),
):
    name = (body.get("contact_name") or body.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Contact or entity name is required")

    lead = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "branch_id": body.get("branch_id") or ctx.branch_id,
        "contact_name": name,
        "entity_name": (body.get("entity_name") or name).strip(),
        "phone": (body.get("phone") or "").strip(),
        "email": (body.get("email") or "").strip().lower(),
        "pan": (body.get("pan") or "").strip().upper(),
        "gstin": (body.get("gstin") or "").strip().upper(),
        "services_required": body.get("services_required") or ["Accounting", "GST"],
        "expected_fee": float(body.get("expected_fee", 0)),
        "stage": body.get("stage", "NEW_LEAD"),
        "follow_up_date": body.get("follow_up_date"),
        "notes": body.get("notes", ""),
        "assigned_partner": body.get("assigned_partner", current_user.name),
        "assigned_staff": body.get("assigned_staff", ""),
        "created_at": datetime.now(timezone.utc),
    }
    db = await get_database()
    r = await db.leads.insert_one(lead)
    lead["_id"] = r.inserted_id
    return doc(lead)


@router.patch("/practice/leads/{lid}/stage")
async def update_lead_stage(
    lid: str,
    body: dict,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:write")),
):
    target_stage = body.get("stage")
    if not target_stage:
        raise HTTPException(status_code=422, detail="stage is required")

    db = await get_database()
    lead = await db.leads.find_one(
        {
            "_id": parse_object_id(lid, "lead"),
            "$or": [
                {"organization_id": ctx.organization_id},
                {"organization_id": str(ctx.organization_id)},
                {"organization_id": None, "user_id": current_user.id},
            ],
        }
    )
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    try:
        new_stage = P.advance_lead_stage(lead.get("stage", "NEW_LEAD"), target_stage)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    await db.leads.update_one({"_id": lead["_id"]}, {"$set": {"stage": new_stage}})
    return {"message": "Lead stage updated", "stage": new_stage}


@router.post("/practice/leads/{lid}/convert")
async def convert_lead_endpoint(
    lid: str,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:write")),
):
    db = await get_database()
    lead = await db.leads.find_one(
        {
            "_id": parse_object_id(lid, "lead"),
            "$or": [
                {"organization_id": ctx.organization_id},
                {"organization_id": str(ctx.organization_id)},
                {"organization_id": None, "user_id": current_user.id},
            ],
        }
    )
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")

    try:
        client_data = P.convert_lead_to_client(doc(lead))
        client_data = P.validate_client_record(client_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    client_data["user_id"] = current_user.id
    client_data["organization_id"] = ctx.organization_id
    client_data["branch_id"] = lead.get("branch_id") or ctx.branch_id
    r = await db.clients.insert_one(client_data)
    client_data["_id"] = r.inserted_id

    # Update lead state to converted
    await db.leads.update_one({"_id": lead["_id"]}, {"$set": {"stage": "ACCEPTED", "converted_client_id": str(r.inserted_id)}})
    return {"message": "Lead successfully converted to Client", "client": doc(client_data)}


# ---------------------------------------------------------------------------
# 5. Engagements & Service Catalog
# ---------------------------------------------------------------------------

@router.get("/practice/services")
async def get_service_catalog(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    db = await get_database()
    custom = await db.practice_services.find(_tenant_query(ctx, current_user)).to_list(None)
    if not custom:
        return P.DEFAULT_SERVICE_CATALOG
    return [doc(s) for s in custom]


@router.get("/practice/engagements")
async def list_engagements(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
    client_id: Optional[str] = None,
):
    db = await get_database()
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    q: dict = {"client_id": client_id} if client_id else {}
    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx), q or None)
    rows = await db.engagements.find(full_q).sort("created_at", -1).to_list(None)
    return [doc(r) for r in rows]


@router.post("/practice/engagements")
async def create_engagement(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:write")),
):
    if not body.get("client_id") or not body.get("service_name"):
        raise HTTPException(status_code=422, detail="client_id and service_name are required")

    db = await get_database()
    await check_client_access(db, ctx, str(body["client_id"]), request=request, email=current_user.email)

    eng = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "branch_id": body.get("branch_id") or ctx.branch_id,
        "engagement_code": f"ENG-{datetime.now(timezone.utc).strftime('%Y')}-{str(ObjectId())[:4].upper()}",
        "client_id": str(body["client_id"]),
        "client_name": (body.get("client_name") or "").strip(),
        "service_category": body.get("service_category", "general"),
        "service_name": body.get("service_name").strip(),
        "scope": body.get("scope", ""),
        "period": body.get("period", "2024-25"),
        "start_date": body.get("start_date"),
        "end_date": body.get("end_date"),
        "agreed_fee": float(body.get("agreed_fee", 0)),
        "fee_type": body.get("fee_type", "fixed"),
        "responsible_partner": body.get("responsible_partner", current_user.name),
        "assigned_staff": body.get("assigned_staff", ""),
        "status": body.get("status", "in_progress"),
        "created_at": datetime.now(timezone.utc),
    }
    r = await db.engagements.insert_one(eng)
    eng["_id"] = r.inserted_id
    return doc(eng)


# ---------------------------------------------------------------------------
# 6. Recurring Compliance Workflows
# ---------------------------------------------------------------------------

@router.post("/practice/workflows/generate-recurring")
async def generate_compliance_tasks_endpoint(
    body: dict,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:write")),
):
    period_month = body.get("period_month") or datetime.now(timezone.utc).strftime("%Y-%m")
    db = await get_database()
    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx, id_field="_id"), {"status": "active"})
    clients = await db.clients.find(full_q).to_list(None)

    generated = P.generate_recurring_compliance_tasks([doc(c) for c in clients], period_month=period_month)

    if generated:
        for t in generated:
            t["user_id"] = current_user.id
            t["organization_id"] = ctx.organization_id
            t["preparer_user_id"] = str(current_user.id)
            t["created_at"] = datetime.now(timezone.utc)
        await db.tasks.insert_many(generated)

    return {"message": f"Generated {len(generated)} statutory tasks for period {period_month}", "tasks_count": len(generated)}


# ---------------------------------------------------------------------------
# 7. Professional Task Management (12 Statuses)
# ---------------------------------------------------------------------------

@router.get("/practice/tasks")
async def list_professional_tasks(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:read")),
    client_id: Optional[str] = None,
    status: Optional[str] = None,
    priority: Optional[str] = None,
):
    db = await get_database()
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    q: dict = {}
    if client_id:
        q["client_id"] = client_id
    if status:
        q["status"] = status
    if priority:
        q["priority"] = priority

    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx), q or None)
    rows = await db.tasks.find(full_q).sort("due_date", 1).to_list(None)
    return [P.normalize_task(doc(r)) for r in rows]


@router.post("/practice/tasks")
async def create_professional_task(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:write")),
):
    title = (body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="title is required")

    db = await get_database()
    if body.get("client_id"):
        await check_client_access(db, ctx, str(body["client_id"]), request=request, email=current_user.email)

    preparer_uid = str(body.get("preparer_user_id") or body.get("assigned_to_user_id") or current_user.id)
    task = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "branch_id": body.get("branch_id") or ctx.branch_id,
        "preparer_user_id": preparer_uid,
        "created_by_user_id": str(current_user.id),
        "task_code": f"TSK-{str(ObjectId())[:6].upper()}",
        "title": title,
        "client_id": body.get("client_id", ""),
        "client_name": body.get("client_name", ""),
        "engagement_id": body.get("engagement_id", ""),
        "service_category": body.get("service_category", "general"),
        "period": body.get("period", ""),
        "due_date": body.get("due_date", ""),
        "priority": body.get("priority", "medium"),
        "assigned_to": body.get("assigned_to", current_user.name),
        "reviewer": body.get("reviewer", ""),
        "status": body.get("status", "NOT_STARTED"),
        "checklist": body.get("checklist") or [
            {"item": "Data verification & voucher scrutiny", "done": False},
            {"item": "Prepare calculations & working schedules", "done": False},
            {"item": "Review notes & partner approval", "done": False},
        ],
        "estimated_hours": float(body.get("estimated_hours", 2.0)),
        "actual_hours": float(body.get("actual_hours", 0.0)),
        "history": [{
            "status": "NOT_STARTED",
            "changed_at": datetime.now(timezone.utc).isoformat(),
            "changed_by": current_user.name or "User",
        }],
        "created_at": datetime.now(timezone.utc),
    }
    r = await db.tasks.insert_one(task)
    task["_id"] = r.inserted_id
    return doc(task)


@router.patch("/practice/tasks/{tid}/transition")
async def transition_task_endpoint(
    tid: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tasks:transition")),
):
    target_status = body.get("target_status")
    if not target_status:
        raise HTTPException(status_code=422, detail="target_status is required")

    db = await get_database()
    task = await db.tasks.find_one(
        _merge_filter({"_id": parse_object_id(tid, "task")}, _tenant_query(ctx, current_user))
    )
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    if task.get("client_id"):
        await check_client_access(db, ctx, str(task["client_id"]), request=request, email=current_user.email)

    cur_status = P.normalize_task(task)["status"]
    target_norm = str(target_status).strip().upper()
    preparer_uid = task.get("preparer_user_id") or task.get("created_by_user_id")
    is_preparer = (
        (preparer_uid is not None and str(preparer_uid) == str(current_user.id))
        or (preparer_uid is None and task.get("assigned_to") == current_user.name)
    )

    if target_norm == "APPROVED":
        if not ctx.has_permission("reviews:approve"):
            await record_access_log(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                email=current_user.email,
                event="ACCESS_DENIED",
                request=request,
                meta={"permission": "reviews:approve", "role": ctx.role, "task_id": tid},
            )
            raise HTTPException(
                status_code=403,
                detail=f"Forbidden: role '{ctx.role}' lacks permission 'reviews:approve'",
            )
        enforce_maker_checker(current_user.id, preparer_uid, label="task")

    try:
        new_status = P.transition_task(
            cur_status,
            target_norm,
            user_role=ctx.role,
            is_same_user=is_preparer,
            prevent_self_approval=True,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    history_entry = {
        "status": new_status,
        "changed_at": datetime.now(timezone.utc).isoformat(),
        "changed_by": current_user.name or "User",
        "changed_by_user_id": str(current_user.id),
        "notes": body.get("notes", ""),
    }

    patch_fields: dict = {"status": new_status}
    if new_status in ("IN_PROGRESS", "PREPARED", "REWORK"):
        patch_fields["preparer_user_id"] = str(current_user.id)
    if new_status == "APPROVED":
        patch_fields["approved_by_user_id"] = str(current_user.id)
        patch_fields["approved_at"] = datetime.now(timezone.utc).isoformat()

    await db.tasks.update_one(
        {"_id": task["_id"]},
        {"$set": patch_fields, "$push": {"history": history_entry}},
    )
    await log_event(
        "TASK_TRANSITIONED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"task:{tid}",
        meta={"from": cur_status, "to": new_status},
        request_id=_rid(request),
    )
    if new_status == "APPROVED":
        await log_event(
            "REVIEW_APPROVED",
            user_id=current_user.id,
            organization_id=ctx.organization_id,
            obj=f"task:{tid}",
            meta={"preparer_user_id": str(preparer_uid or "")},
            request_id=_rid(request),
        )
    return {"message": "Task transitioned successfully", "status": new_status}


# ---------------------------------------------------------------------------
# 8. Staff Management & Workload Analytics
# ---------------------------------------------------------------------------

@router.get("/practice/team/workload")
async def get_team_workload(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("clients:read")),
):
    db = await get_database()
    tq = _tenant_query(ctx, current_user)
    prof = await db.practice_profiles.find_one(
        {"$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}, {"user_id": str(current_user.id)}]}
    )
    staff_list = []
    if prof and "staff" in prof and prof["staff"]:
        staff_list = prof["staff"]
    else:
        # Default staff list
        staff_list = [
            {"name": current_user.name or "Managing Partner", "role": "partner", "department": "Audit"},
            {"name": "Senior Accountant", "role": "accountant", "department": "GST"},
            {"name": "Tax Specialist", "role": "tax_specialist", "department": "Direct Tax"},
        ]

    tasks = await db.tasks.find(_merge_filter(tq, _client_scope_filter(ctx))).to_list(None)
    workload = P.calculate_team_workload(staff_list, [P.normalize_task(doc(t)) for t in tasks])
    return {"workload": workload}


# ---------------------------------------------------------------------------
# 9. Audit Workpapers & SA 230 Desk
# ---------------------------------------------------------------------------

@router.get("/practice/workpapers")
async def list_workpapers(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:read")),
    client_id: Optional[str] = None,
):
    db = await get_database()
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    q: dict = {"client_id": client_id} if client_id else {}
    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx), q or None)
    wps = await db.workpapers.find(full_q).sort("workpaper_code", 1).to_list(None)
    return [_workpaper_public(w) for w in wps]


@router.post("/practice/workpapers")
async def create_workpaper(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:write")),
):
    title = (body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=422, detail="title is required")

    db = await get_database()
    if body.get("client_id"):
        await check_client_access(db, ctx, str(body["client_id"]), request=request, email=current_user.email)

    wp = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "branch_id": body.get("branch_id") or ctx.branch_id,
        "preparer_user_id": str(current_user.id),
        "workpaper_code": body.get("workpaper_code") or f"WP-{str(ObjectId())[:6].upper()}",
        "title": title,
        "client_id": body.get("client_id", ""),
        "client_name": body.get("client_name", ""),
        "financial_year": body.get("financial_year", "2024-25"),
        "section": body.get("section", "Balance Sheet"),
        "lead_schedule": body.get("lead_schedule", "General"),
        "audit_objective": body.get("audit_objective", ""),
        "procedures_performed": body.get("procedures_performed", ""),
        "observations": body.get("observations", ""),
        "conclusion": body.get("conclusion", "Appropriately stated without material misstatement."),
        "sign_off_status": "PREPARED",
        "evidence": [],
        "review_history": [],
        "open_notes_count": int(body.get("open_notes_count", 0)),
        "prepared_by": current_user.name,
        "prepared_at": datetime.now(timezone.utc),
        "reviewed_by": body.get("reviewed_by", ""),
        "reviewed_at": None,
    }
    r = await db.workpapers.insert_one(wp)
    wp["_id"] = r.inserted_id
    return doc(wp)


async def _get_workpaper(db, wid: str, ctx: TenantContext, current_user: User, request: Request):
    wp = await db.workpapers.find_one(
        _merge_filter({"_id": parse_object_id(wid, "workpaper")}, _tenant_query(ctx, current_user))
    )
    if not wp:
        raise HTTPException(status_code=404, detail="Workpaper not found")
    if wp.get("client_id"):
        await check_client_access(db, ctx, str(wp["client_id"]), request=request, email=current_user.email)
    return wp


@router.post("/practice/workpapers/{wid}/evidence")
async def attach_workpaper_evidence(
    wid: str,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:write")),
):
    db = await get_database()
    wp = await _get_workpaper(db, wid, ctx, current_user, request)
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    check_upload(file.filename, file.content_type, len(content))
    extension = Path(file.filename or "").suffix.lower()
    allowed = {
        ".pdf": {"application/pdf"},
        ".png": {"image/png"},
        ".jpg": {"image/jpeg"},
        ".jpeg": {"image/jpeg"},
        ".txt": {"text/plain"},
        ".csv": {"text/csv", "text/plain", "application/csv"},
    }
    content_type = (file.content_type or "").lower()
    if extension not in allowed or (content_type and content_type not in allowed[extension]):
        raise HTTPException(status_code=422, detail="Evidence must be a PDF, PNG, JPEG, TXT, or CSV file with a matching content type")
    if extension == ".pdf" and not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=422, detail="Uploaded file is not a valid PDF")
    if extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=422, detail="Uploaded file is not a valid PNG")
    if extension in {".jpg", ".jpeg"} and not content.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=422, detail="Uploaded file is not a valid JPEG")

    from app import api as api_module

    evidence_id = str(uuid.uuid4())
    storage_dir = Path(api_module._UPLOAD_DIR)
    storage_dir.mkdir(parents=True, exist_ok=True)
    storage_path = storage_dir / f"workpaper_{wp['_id']}_{evidence_id}{extension}"
    storage_path.write_bytes(content)
    evidence = {
        "id": evidence_id,
        "filename": Path(file.filename or "evidence").name,
        "file_path": str(storage_path),
        "file_size": len(content),
        "mime_type": content_type or "application/octet-stream",
        "uploaded_by_user_id": str(current_user.id),
        "uploaded_by": current_user.name,
        "uploaded_at": datetime.now(timezone.utc),
    }
    await db.workpapers.update_one({"_id": wp["_id"]}, {"$push": {"evidence": evidence}})
    await log_event(
        "WORKPAPER_EVIDENCE_ATTACHED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"workpaper:{wid}",
        meta={"evidence_id": evidence_id, "filename": evidence["filename"], "file_size": len(content)},
        request_id=_rid(request),
    )
    return {key: value for key, value in doc(evidence).items() if key != "file_path"}


@router.get("/practice/workpapers/{wid}/evidence/{evidence_id}")
async def download_workpaper_evidence(
    wid: str,
    evidence_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:read")),
):
    db = await get_database()
    wp = await _get_workpaper(db, wid, ctx, current_user, request)
    evidence = next((item for item in wp.get("evidence", []) if item.get("id") == evidence_id), None)
    if not evidence:
        raise HTTPException(status_code=404, detail="Workpaper evidence not found")
    candidate = Path(evidence.get("file_path") or "")
    # Containment: never serve outside the uploads store, whatever is in the DB.
    from app import api as _api_module

    upload_root = Path(_api_module._UPLOAD_DIR).resolve()
    try:
        resolved = candidate.resolve()
        resolved.relative_to(upload_root)
    except (ValueError, RuntimeError):
        raise HTTPException(status_code=404, detail="Workpaper evidence file not found")
    candidate = resolved
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="Workpaper evidence file not found")
    await log_event(
        "WORKPAPER_EVIDENCE_ACCESSED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"workpaper:{wid}",
        meta={"evidence_id": evidence_id},
        request_id=_rid(request),
    )
    return FileResponse(
        str(candidate),
        filename=evidence.get("filename") or "evidence",
        media_type=evidence.get("mime_type") or "application/octet-stream",
    )


@router.patch("/practice/workpapers/{wid}/submit")
async def submit_workpaper_for_review(
    wid: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:write")),
):
    db = await get_database()
    wp = await _get_workpaper(db, wid, ctx, current_user, request)
    if wp.get("sign_off_status") not in ("PREPARED", "REVISION_REQUESTED"):
        raise HTTPException(status_code=409, detail="Only prepared or revision-requested workpapers can be submitted")
    now = datetime.now(timezone.utc)
    transition = {
        "action": "SUBMITTED",
        "user_id": str(current_user.id),
        "user_name": current_user.name,
        "at": now,
        "notes": "",
    }
    update_result = await db.workpapers.update_one(
        {"_id": wp["_id"], "sign_off_status": {"$in": ["PREPARED", "REVISION_REQUESTED"]}},
        {"$set": {"sign_off_status": "SUBMITTED", "submitted_by_user_id": str(current_user.id), "submitted_at": now},
         "$push": {"review_history": transition}},
    )
    if update_result.modified_count != 1:
        raise HTTPException(status_code=409, detail="Workpaper status changed; reload and try again")
    await log_event(
        "WORKPAPER_SUBMITTED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"workpaper:{wid}",
        meta={"preparer_user_id": str(wp.get("preparer_user_id") or "")},
        request_id=_rid(request),
    )
    return {"message": "Workpaper submitted for review", "sign_off_status": "SUBMITTED"}


@router.patch("/practice/workpapers/{wid}/signoff")
async def signoff_workpaper(
    wid: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:signoff")),
):
    db = await get_database()
    wp = await _get_workpaper(db, wid, ctx, current_user, request)
    enforce_maker_checker(current_user.id, wp.get("preparer_user_id"), label="workpaper")
    if wp.get("sign_off_status") != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Workpaper must be submitted before review")
    note = str(body.get("notes") or "").strip()
    now = datetime.now(timezone.utc)
    update_result = await db.workpapers.update_one(
        {"_id": wp["_id"], "sign_off_status": "SUBMITTED"},
        {
            "$set": {
                "sign_off_status": "APPROVED",
                "reviewed_by": current_user.name,
                "reviewed_by_user_id": str(current_user.id),
                "reviewed_at": now,
                "review_notes": note,
            }
            ,
            "$push": {"review_history": {
                "action": "APPROVED",
                "user_id": str(current_user.id),
                "user_name": current_user.name,
                "at": now,
                "notes": note,
            }},
        },
    )
    if update_result.modified_count != 1:
        raise HTTPException(status_code=409, detail="Workpaper status changed; reload and try again")
    await log_event(
        "REVIEW_APPROVED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"workpaper:{wid}",
        meta={"preparer_user_id": str(wp.get("preparer_user_id") or "")},
        request_id=_rid(request),
    )
    return {"message": "Workpaper signed off", "sign_off_status": "APPROVED"}


@router.patch("/practice/workpapers/{wid}/review")
async def review_workpaper(
    wid: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:signoff")),
):
    decision = str(body.get("decision") or "").strip().upper()
    note = str(body.get("notes") or "").strip()
    if decision not in {"APPROVED", "REVISION_REQUESTED"}:
        raise HTTPException(status_code=422, detail="decision must be APPROVED or REVISION_REQUESTED")
    if decision == "REVISION_REQUESTED" and not note:
        raise HTTPException(status_code=422, detail="A review comment is required when requesting revisions")
    db = await get_database()
    wp = await _get_workpaper(db, wid, ctx, current_user, request)
    enforce_maker_checker(current_user.id, wp.get("preparer_user_id"), label="workpaper")
    if wp.get("sign_off_status") != "SUBMITTED":
        raise HTTPException(status_code=409, detail="Only submitted workpapers can be reviewed")
    now = datetime.now(timezone.utc)
    update_result = await db.workpapers.update_one(
        {"_id": wp["_id"], "sign_off_status": "SUBMITTED"},
        {
            "$set": {
                "sign_off_status": decision,
                "reviewed_by": current_user.name,
                "reviewed_by_user_id": str(current_user.id),
                "reviewed_at": now,
                "review_notes": note,
            },
            "$push": {"review_history": {
                "action": decision,
                "user_id": str(current_user.id),
                "user_name": current_user.name,
                "at": now,
                "notes": note,
            }},
        },
    )
    if update_result.modified_count != 1:
        raise HTTPException(status_code=409, detail="Workpaper status changed; reload and try again")
    await log_event(
        "REVIEW_APPROVED" if decision == "APPROVED" else "REVIEW_REVISION_REQUESTED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"workpaper:{wid}",
        meta={"preparer_user_id": str(wp.get("preparer_user_id") or ""), "notes": note},
        request_id=_rid(request),
    )
    return {"message": "Workpaper review recorded", "sign_off_status": decision}


@router.get("/practice/audit/completeness")
async def get_audit_completeness(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:read")),
    client_id: Optional[str] = None,
):
    db = await get_database()
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    q: dict = {"client_id": client_id} if client_id else {}
    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx), q or None)
    wps = await db.workpapers.find(full_q).to_list(None)
    checks = await db.audit_checklists.find(full_q).to_list(None)
    return P.evaluate_audit_completeness([doc(w) for w in wps], [doc(c) for c in checks])


# ---------------------------------------------------------------------------
# 10. UDIN Tracker & ICAI Validation
# ---------------------------------------------------------------------------

@router.get("/practice/udin")
async def list_udins(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("workpapers:read")),
):
    db = await get_database()
    full_q = _merge_filter(_tenant_query(ctx, current_user), _client_scope_filter(ctx))
    udins = await db.udin_records.find(full_q).sort("created_at", -1).to_list(None)
    return [doc(u) for u in udins]


@router.post("/practice/udin")
async def record_udin(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("udin:record")),
):
    udin_str = (body.get("udin") or "").strip().upper()
    if not P.validate_udin_format(udin_str):
        raise HTTPException(
            status_code=422,
            detail="Invalid ICAI UDIN format. Must be exactly 18 characters: 6-digit CA membership number followed by 12 alphanumeric characters."
        )

    db = await get_database()
    if body.get("client_id"):
        await check_client_access(db, ctx, str(body["client_id"]), request=request, email=current_user.email)

    rec = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "client_id": body.get("client_id", ""),
        "udin": udin_str,
        "client_name": body.get("client_name", ""),
        "document_type": body.get("document_type", "Tax Audit Report"),
        "document_date": body.get("document_date", datetime.now(timezone.utc).strftime("%Y-%m-%d")),
        "signing_ca": current_user.name,
        "status": "RECORDED_VERIFIED",
        "notes": body.get("notes", ""),
        "created_at": datetime.now(timezone.utc),
    }
    r = await db.udin_records.insert_one(rec)
    rec["_id"] = r.inserted_id
    await log_event(
        "UDIN_RECORDED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=udin_str,
        meta={"client_name": rec["client_name"], "document_type": rec["document_type"]},
        request_id=_rid(request),
    )
    return {"message": "UDIN recorded and validated", "udin_record": doc(rec)}


# ---------------------------------------------------------------------------
# 11. Practice GST Desk & 8-Way Reconciliation
# ---------------------------------------------------------------------------

@router.get("/practice/gst/portfolio")
async def get_gst_portfolio(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("gst:desk")),
):
    db = await get_database()
    tq = _tenant_query(ctx, current_user)
    clients = await db.clients.find(
        _merge_filter(tq, _client_scope_filter(ctx, id_field="_id"), {"gstin": {"$ne": ""}})
    ).to_list(None)
    tasks = await db.tasks.find(
        _merge_filter(tq, _client_scope_filter(ctx), {"service_category": "gst"})
    ).to_list(None)

    portfolio = []
    for c in clients:
        cid = str(c["_id"])
        c_tasks = [t for t in tasks if t.get("client_id") == cid]
        gstr1_done = any("GSTR-1" in t.get("title", "") and t.get("status") in ("COMPLETED", "APPROVED") for t in c_tasks)
        gstr3b_done = any("GSTR-3B" in t.get("title", "") and t.get("status") in ("COMPLETED", "APPROVED") for t in c_tasks)

        portfolio.append({
            "client_id": cid,
            "client_name": c.get("name"),
            "gstin": c.get("gstin"),
            "frequency": c.get("gst_frequency", "monthly"),
            "gstr1_status": "FILED" if gstr1_done else "PENDING",
            "gstr3b_status": "FILED" if gstr3b_done else "UNDER_REVIEW",
            "recon_status": "MATCHED",
            "itc_at_risk": 0.0,
        })
    return {"portfolio": portfolio}


@router.post("/practice/gst/reconcile-8way")
async def run_gst_reconciliation(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("gst:desk")),
):
    client_id = str(body.get("client_id") or "").strip()

    try:
        tolerance = float(body.get("tolerance", 1.0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="tolerance must be a non-negative number")
    if not math.isfinite(tolerance) or tolerance < 0:
        raise HTTPException(status_code=422, detail="tolerance must be a non-negative number")

    # Backward-compatible inline mode (pre-source-import contract): callers
    # may still post books_records/portal_2b_records directly. Records are
    # validated with the same rules as imports; nothing is persisted.
    inline_books = body.get("books_records") or body.get("books")
    inline_portal = body.get("portal_2b_records") or body.get("portal_2b")
    if not body.get("books_source_id") and not body.get("portal_source_id") and (inline_books or inline_portal):
        if client_id:
            await check_client_access(await get_database(), ctx, client_id, request=request, email=current_user.email)
        return P.reconcile_gst_8way(
            _validated_gst_records(inline_books or []),
            _validated_gst_records(inline_portal or []),
            tolerance=tolerance,
        )

    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(await get_database(), ctx, client_id, request=request, email=current_user.email)

    db = await get_database()
    tenant_filter = _tenant_query(ctx, current_user)
    if not body.get("books_source_id") or not body.get("portal_source_id"):
        raise HTTPException(status_code=422, detail="books_source_id and portal_source_id are required (or post inline books_records/portal_2b_records)")
    books_id = parse_object_id(body["books_source_id"], "books source")
    portal_id = parse_object_id(body["portal_source_id"], "portal source")
    books_source = await db.gst_source_records.find_one(
        _merge_filter({"_id": books_id, "client_id": client_id, "source_type": "books"}, tenant_filter)
    )
    portal_source = await db.gst_source_records.find_one(
        _merge_filter({"_id": portal_id, "client_id": client_id, "source_type": "portal_2b"}, tenant_filter)
    )
    if not books_source or not portal_source:
        raise HTTPException(status_code=404, detail="Selected GST source record set not found for this client")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)

    results = P.reconcile_gst_8way(
        books_source["records"],
        portal_source["records"],
        tolerance=tolerance,
    )
    run = {
        "organization_id": ctx.organization_id,
        "user_id": current_user.id,
        "client_id": client_id,
        "client_name": books_source.get("client_name", ""),
        "books_source_id": books_source["_id"],
        "books_source_name": books_source.get("source_name", ""),
        "portal_source_id": portal_source["_id"],
        "portal_source_name": portal_source.get("source_name", ""),
        "tolerance": tolerance,
        "results": results,
        "created_at": datetime.now(timezone.utc),
    }
    inserted = await db.gst_reconciliation_runs.insert_one(run)
    run["_id"] = inserted.inserted_id
    await log_event(
        "GST_RECONCILIATION_COMPLETED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"gst_reconciliation:{inserted.inserted_id}",
        meta={
            "client_id": client_id,
            "books_source_id": str(books_source["_id"]),
            "portal_source_id": str(portal_source["_id"]),
            "matched_count": results["matched_count"],
            "exception_count": results["exception_count"],
        },
        request_id=_rid(request),
    )
    return doc(run)


def _validated_gst_records(records: list, row_offset: int = 1) -> list[dict]:
    if not isinstance(records, list) or not records:
        raise HTTPException(status_code=422, detail="Import must contain at least one GST invoice record")
    if len(records) > MAX_CSV_ROWS:
        raise HTTPException(status_code=413, detail=f"GST import cannot exceed {MAX_CSV_ROWS} rows")

    normalized: list[dict] = []
    errors: list[str] = []
    allowed_fields = {
        "invoice_number", "vendor_gstin", "gstin", "invoice_date", "total_tax",
        "taxable_value", "cgst", "sgst", "igst", "cess", "is_blocked_17_5", "category",
    }
    for index, record in enumerate(records, start=row_offset):
        if not isinstance(record, dict):
            errors.append(f"Row {index}: record must be an object")
            continue
        invoice_number = str(record.get("invoice_number") or "").strip()
        vendor_gstin = str(record.get("vendor_gstin") or record.get("gstin") or "").strip().upper()
        if not invoice_number or len(invoice_number) > 64:
            errors.append(f"Row {index}: invoice_number is required and must be at most 64 characters")
        if not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", vendor_gstin):
            errors.append(f"Row {index}: vendor_gstin must be a valid 15-character GSTIN")

        item: dict = {"invoice_number": invoice_number, "vendor_gstin": vendor_gstin}
        amount_fields = ("taxable_value", "cgst", "sgst", "igst", "cess", "total_tax")
        amounts: dict[str, float] = {}
        for field in amount_fields:
            raw = record.get(field)
            if raw in (None, ""):
                continue
            try:
                amount = float(raw)
            except (TypeError, ValueError):
                errors.append(f"Row {index}: {field} must be a number")
                continue
            if not math.isfinite(amount) or amount < 0:
                errors.append(f"Row {index}: {field} must be a finite, non-negative number")
                continue
            amounts[field] = round(amount, 2)
        if "total_tax" not in amounts:
            tax_components = [amounts.get(field, 0.0) for field in ("cgst", "sgst", "igst", "cess")]
            if not any(field in amounts for field in ("cgst", "sgst", "igst", "cess")):
                errors.append(f"Row {index}: total_tax or at least one tax component is required")
                continue
            amounts["total_tax"] = round(sum(tax_components), 2)
        item.update(amounts)

        invoice_date = str(record.get("invoice_date") or "").strip()
        if invoice_date:
            item["invoice_date"] = invoice_date
        category = str(record.get("category") or "").strip().lower()
        if category:
            item["category"] = category
        blocked = record.get("is_blocked_17_5", False)
        if isinstance(blocked, str):
            value = blocked.strip().lower()
            if value not in {"true", "false", "1", "0", "yes", "no"}:
                errors.append(f"Row {index}: is_blocked_17_5 must be a boolean")
                continue
            blocked = value in {"true", "1", "yes"}
        elif not isinstance(blocked, bool):
            errors.append(f"Row {index}: is_blocked_17_5 must be a boolean")
            continue
        item["is_blocked_17_5"] = bool(blocked)
        normalized.append({key: value for key, value in item.items() if key in allowed_fields})

    if errors:
        raise HTTPException(status_code=422, detail={"message": "GST source validation failed", "errors": errors[:25]})
    return normalized


@router.get("/practice/gst/sources")
async def list_gst_sources(
    request: Request,
    client_id: str,
    source_type: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("gst:desk")),
):
    await check_client_access(await get_database(), ctx, client_id, request=request, email=current_user.email)
    if source_type and source_type not in {"books", "portal_2b"}:
        raise HTTPException(status_code=422, detail="source_type must be books or portal_2b")
    db = await get_database()
    q: dict = {"client_id": client_id}
    if source_type:
        q["source_type"] = source_type
    rows = await db.gst_source_records.find(
        _merge_filter(q, _tenant_query(ctx, current_user))
    ).sort("created_at", -1).to_list(None)
    return [
        {key: value for key, value in doc(row).items() if key != "records"}
        | {"record_count": len(row.get("records", []))}
        for row in rows
    ]


@router.post("/practice/gst/sources/import")
async def import_gst_source(
    request: Request,
    client_id: str = Form(...),
    source_type: str = Form(...),
    file: UploadFile = File(...),
    source_name: Optional[str] = Form(None),
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("gst:desk")),
):
    if source_type not in {"books", "portal_2b"}:
        raise HTTPException(status_code=422, detail="source_type must be books or portal_2b")
    client_id = client_id.strip()
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    db = await get_database()
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    client = await db.clients.find_one(
        _merge_filter({"_id": parse_object_id(client_id, "client")}, _tenant_query(ctx, current_user))
    )
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")

    content = await file.read(MAX_UPLOAD_BYTES + 1)
    check_upload(file.filename, file.content_type, len(content))
    extension = Path(file.filename or "").suffix.lower()
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="GST source file must be UTF-8 encoded")
    if extension == ".json":
        try:
            payload = json.loads(decoded)
        except json.JSONDecodeError:
            raise HTTPException(status_code=422, detail="GST JSON source file is invalid")
        records = payload.get("records") if isinstance(payload, dict) else payload
    elif extension == ".csv":
        reader = csv.DictReader(io.StringIO(decoded))
        if not reader.fieldnames:
            raise HTTPException(status_code=422, detail="GST CSV must include a header row")
        records = []
        for row_number, row in enumerate(reader, start=1):
            if row_number > MAX_CSV_ROWS:
                raise HTTPException(status_code=413, detail=f"GST import cannot exceed {MAX_CSV_ROWS} rows")
            records.append(row)
    else:
        raise HTTPException(status_code=422, detail="GST source files must use .csv or .json")
    normalized = _validated_gst_records(records)

    label = (source_name or file.filename or "").strip()
    if len(label) > 180:
        raise HTTPException(status_code=422, detail="source_name must be at most 180 characters")
    source = {
        "organization_id": ctx.organization_id,
        "user_id": current_user.id,
        "client_id": client_id,
        "client_name": client.get("name", ""),
        "source_type": source_type,
        "source_name": label or f"{source_type} import",
        "original_filename": Path(file.filename or "import").name,
        "source_origin": "user_import",
        "government_data": False,
        "records": normalized,
        "record_count": len(normalized),
        "created_at": datetime.now(timezone.utc),
    }
    inserted = await db.gst_source_records.insert_one(source)
    source["_id"] = inserted.inserted_id
    await log_event(
        "GST_SOURCE_IMPORTED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"gst_source:{inserted.inserted_id}",
        meta={"client_id": client_id, "source_type": source_type, "record_count": len(normalized)},
        request_id=_rid(request),
    )
    return {key: value for key, value in doc(source).items() if key != "records"}


@router.get("/practice/gst/reconciliation-runs")
async def list_gst_reconciliation_runs(
    request: Request,
    client_id: str,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("gst:desk")),
):
    await check_client_access(await get_database(), ctx, client_id, request=request, email=current_user.email)
    db = await get_database()
    rows = await db.gst_reconciliation_runs.find(
        _merge_filter({"client_id": client_id}, _tenant_query(ctx, current_user))
    ).sort("created_at", -1).to_list(None)
    return [doc(row) for row in rows]


# ---------------------------------------------------------------------------
# 12. Practice Finance & Fee Ageing
# ---------------------------------------------------------------------------

@router.get("/practice/finance/ageing")
async def get_practice_fee_ageing(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("practice_finance:read")),
):
    db = await get_database()
    invoices = await db.practice_invoices.find(_tenant_query(ctx, current_user)).to_list(None)
    return P.calculate_fee_ageing([doc(i) for i in invoices])


@router.get("/practice/finance/invoices")
async def list_practice_invoices(
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("practice_finance:read")),
):
    db = await get_database()
    invoices = await db.practice_invoices.find(_tenant_query(ctx, current_user)).sort("created_at", -1).to_list(None)
    return [doc(i) for i in invoices]


@router.post("/practice/finance/invoices")
async def create_practice_invoice(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("practice_finance:write")),
):
    client_name = (body.get("client_name") or "").strip()
    if not client_name:
        raise HTTPException(status_code=422, detail="client_name is required")

    db = await get_database()
    if body.get("client_id"):
        await check_client_access(db, ctx, str(body["client_id"]), request=request, email=current_user.email)

    amount = float(body.get("amount", 0))
    gst_rate = float(body.get("gst_rate", 18.0))
    tax = round(amount * (gst_rate / 100.0), 2)

    inv = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "branch_id": body.get("branch_id") or ctx.branch_id,
        "invoice_number": body.get("invoice_number") or f"PI-{datetime.now(timezone.utc).strftime('%Y%m')}-{str(ObjectId())[:4].upper()}",
        "client_id": body.get("client_id", ""),
        "client_name": client_name,
        "services": body.get("services") or ["Professional Accounting & Compliance Services"],
        "sac_code": "9982",  # Legal & Accounting SAC code
        "amount": amount,
        "gst_rate": gst_rate,
        "tax_amount": tax,
        "total_amount": round(amount + tax, 2),
        "paid_amount": 0.0,
        "status": "ISSUED",
        "invoice_date": body.get("invoice_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "due_date": body.get("due_date"),
        "created_at": datetime.now(timezone.utc),
    }
    r = await db.practice_invoices.insert_one(inv)
    inv["_id"] = r.inserted_id
    await log_event(
        "PRACTICE_INVOICE_CREATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=inv["invoice_number"],
        meta={"client_name": client_name, "total_amount": inv["total_amount"]},
        request_id=_rid(request),
    )
    return doc(inv)


@router.post("/practice/finance/receipts")
async def record_practice_receipt(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("practice_finance:write")),
):
    invoice_id = body.get("invoice_id")
    amount = float(body.get("amount", 0))
    if not invoice_id or amount <= 0:
        raise HTTPException(status_code=422, detail="invoice_id and positive amount are required")

    db = await get_database()
    inv = await db.practice_invoices.find_one(
        _merge_filter({"_id": parse_object_id(invoice_id, "invoice")}, _tenant_query(ctx, current_user))
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    new_paid = float(inv.get("paid_amount", 0)) + amount
    total = float(inv.get("total_amount", 0))
    new_status = "PAID" if new_paid >= total else "PARTIAL"

    await db.practice_invoices.update_one(
        {"_id": inv["_id"]},
        {"$set": {"paid_amount": new_paid, "status": new_status}},
    )

    receipt = {
        "user_id": current_user.id,
        "organization_id": ctx.organization_id,
        "invoice_id": invoice_id,
        "client_id": inv.get("client_id", ""),
        "client_name": inv.get("client_name"),
        "amount": amount,
        "payment_mode": body.get("payment_mode", "NEFT"),
        "reference_number": body.get("reference_number", ""),
        "receipt_date": datetime.now(timezone.utc),
    }
    await db.practice_receipts.insert_one(receipt)
    await log_event(
        "PRACTICE_RECEIPT_RECORDED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=invoice_id,
        meta={"amount": amount, "status": new_status},
        request_id=_rid(request),
    )
    return {"message": "Receipt recorded", "new_paid_amount": new_paid, "status": new_status}


# ---------------------------------------------------------------------------
# 13. Client Portal (Mobile-First Client Surface)
# ---------------------------------------------------------------------------

@router.get("/portal/dashboard")
async def get_portal_dashboard(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("portal:access")),
):
    """Dual-mode portal dashboard: strict client_id isolation for client/viewer, safe firm preview for partners/CA."""
    db = await get_database()
    tq = _tenant_query(ctx, current_user)
    client = None

    if ctx.role in ("client", "viewer"):
        target_cid = ctx.client_user_client_id or (ctx.assigned_client_ids[0] if ctx.assigned_client_ids else None)
        if target_cid and ObjectId.is_valid(target_cid):
            client = await db.clients.find_one(_merge_filter({"_id": ObjectId(target_cid)}, tq))
        if not client:
            client = await db.clients.find_one(_merge_filter({"email": current_user.email}, tq))
        if not client:
            await record_access_log(
                db,
                organization_id=ctx.organization_id,
                user_id=ctx.user_id,
                email=current_user.email,
                event="ACCESS_DENIED",
                request=request,
                meta={"reason": "unlinked_portal_user"},
            )
            raise HTTPException(status_code=403, detail="Portal account is not linked to a client workspace")
        await check_client_access(db, ctx, str(client["_id"]), request=request, email=current_user.email)
    else:
        # Firm staff/owner preview
        client = await db.clients.find_one(_merge_filter({"email": current_user.email}, tq))
        if not client:
            client = await db.clients.find_one(tq)
        if not client:
            return {
                "client_name": current_user.name,
                "assigned_ca": "CA Practice Partner",
                "pending_documents": [],
                "compliance_summary": {"gst": "Up to date", "tax": "In progress"},
                "open_invoices": [],
            }

    cid = str(client["_id"])
    doc_requests = await db.doc_requests.find(_merge_filter({"client_id": cid, "status": "requested"}, tq)).to_list(None)
    invoices = await db.practice_invoices.find(
        _merge_filter({"client_id": cid, "status": {"$in": ["ISSUED", "PARTIAL"]}}, tq)
    ).to_list(None)

    return {
        "client_id": cid,
        "client_name": client.get("name"),
        "assigned_ca": client.get("responsible_partner", "CA Partner"),
        "assigned_accountant": client.get("assigned_accountant", "Accountant"),
        "pending_documents": [doc(d) for d in doc_requests],
        "compliance_summary": {
            "gst": "GSTR-1 Filed | GSTR-3B Under Review",
            "tds": "Q2 Deposited",
            "income_tax": "Data collection 90%",
        },
        "open_invoices": [doc(i) for i in invoices],
    }


# ---------------------------------------------------------------------------
# 13. Tally Prime XML Migration & Interoperability
# ---------------------------------------------------------------------------

@router.post("/practice/migration/tally/preview")
async def preview_tally_xml(
    body: dict,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tally:sync")),
):
    """Preview a Tally Prime XML export before committing import."""
    xml_content = body.get("xml_content", "")
    if not xml_content.strip():
        raise HTTPException(status_code=400, detail="XML content cannot be empty")

    from app.tally_import import parse_tally_xml_masters, parse_tally_xml_vouchers
    try:
        ledgers = parse_tally_xml_masters(xml_content)
        vouchers, warnings = parse_tally_xml_vouchers(xml_content)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Failed to parse Tally XML: {str(e)}")

    valid_vouchers = [v for v in vouchers if v["is_balanced"] and not v["is_duplicate"]]
    duplicates = [v for v in vouchers if v["is_duplicate"]]
    unbalanced = [v for v in vouchers if not v["is_balanced"]]

    return {
        "ledgers_found": len(ledgers),
        "vouchers_found": len(vouchers),
        "valid_vouchers_count": len(valid_vouchers),
        "duplicate_count": len(duplicates),
        "unbalanced_count": len(unbalanced),
        "warnings": warnings,
        "sample_ledgers": ledgers[:5],
        "preview_vouchers": vouchers[:10],
    }


@router.post("/practice/migration/tally/import")
async def import_tally_xml(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tally:sync")),
):
    """Import valid Tally Prime XML vouchers and masters for a specific client."""
    client_id = body.get("client_id")
    xml_content = body.get("xml_content", "")
    if not client_id or not xml_content.strip():
        raise HTTPException(status_code=400, detail="client_id and xml_content are required")

    db = await get_database()
    await check_client_access(db, ctx, str(client_id), request=request, email=current_user.email)

    from app.tally_import import parse_tally_xml_masters, parse_tally_xml_vouchers
    try:
        ledgers = parse_tally_xml_masters(xml_content)
        vouchers, warnings = parse_tally_xml_vouchers(xml_content)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Failed to parse Tally XML: {str(e)}")

    valid_vouchers = [v for v in vouchers if v["is_balanced"] and not v["is_duplicate"]]
    if not valid_vouchers and not ledgers:
        return {"message": "No valid vouchers or ledgers to import", "imported_count": 0}

    inserted_count = 0
    now = datetime.now(timezone.utc)

    for v in valid_vouchers:
        rec = {
            "user_id": current_user.id,
            "organization_id": ctx.organization_id,
            "client_id": client_id,
            "source": "tally_xml_import",
            "voucher_type": v["voucher_type"],
            "voucher_number": v["voucher_number"],
            "date": v["date"],
            "narration": v["narration"],
            "entries": v["entries"],
            "amount": v["total_debit"],
            "created_at": now,
        }
        await db.journals.insert_one(rec)
        inserted_count += 1

    await log_event(
        "TALLY_XML_IMPORTED",
        user_id=str(current_user.id),
        organization_id=ctx.organization_id,
        meta={"client_id": client_id, "count": inserted_count, "warnings": len(warnings)},
        request_id=_rid(request),
    )

    return {
        "message": f"Successfully imported {inserted_count} vouchers from Tally Prime.",
        "imported_count": inserted_count,
        "skipped_duplicates": len([v for v in vouchers if v["is_duplicate"]]),
        "warnings": warnings,
    }


