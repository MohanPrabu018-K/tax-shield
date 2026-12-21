"""Client Onboarding & Bulk Data Migration API Router (Phase 4).

Mounts under `/api/practice/migration/*`.
Gated via RBAC (`clients:bulk_import` / `clients:read`) and SaaS plan feature
(`bulk_migration`), plus `commerce.check_limit(..., "clients")` cap enforcement.
Never silently overwrites existing client records.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.audit import log_event
from app.auth import get_current_active_user
from app.commerce import check_limit, entitlement, require_plan_feature
from app.database import get_database
from app.migration import (
    CANONICAL_HEADERS,
    generate_csv_template,
    generate_xlsx_template,
    parse_csv_bytes,
    parse_xlsx_bytes,
    validate_and_preview_rows,
)
from app.models import User
from app.rbac import TenantContext, require_permission
from app.validation import parse_object_id

router = APIRouter(prefix="/api/practice/migration", tags=["Client Migration"])


def _rid(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


def _serialize(value: Any) -> Any:
    if isinstance(value, list):
        return [_serialize(v) for v in value]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            out[k] = _serialize(v)
        if "_id" in value and "id" not in out:
            out["id"] = str(value["_id"])
        return out
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _org_clients_query(ctx: TenantContext, current_user: User) -> dict:
    return {
        "$or": [
            {"organization_id": ctx.organization_id},
            {"organization_id": ctx.organization_id_str},
            {"organization_id": None, "user_id": current_user.id},
        ]
    }


def _org_jobs_query(ctx: TenantContext, current_user: User) -> dict:
    return {
        "$or": [
            {"organization_id": ctx.organization_id},
            {"organization_id": ctx.organization_id_str},
            {"organization_id": None, "user_id": current_user.id},
        ]
    }


def _detect_file_type(filename: str, raw_bytes: bytes = b"", explicit_type: str = "") -> str:
    ext = (explicit_type or "").strip().lower().lstrip(".")
    if ext in ("csv", "xlsx"):
        return ext
    fname_lower = (filename or "").strip().lower()
    if fname_lower.endswith(".xlsx") or raw_bytes[:2] == b"PK":
        return "xlsx"
    return "csv"


@router.get("/template")
async def download_migration_template(
    format: str = Query("csv", pattern="^(csv|xlsx)$"),
    include_sample: bool = Query(True),
    ctx: TenantContext = Depends(require_permission("clients:read")),
    _plan: dict = Depends(require_plan_feature("bulk_migration")),
):
    """Download sample CSV or XLSX client bulk-import template."""
    fmt = (format or "csv").strip().lower()
    if fmt == "xlsx":
        content = generate_xlsx_template(include_sample=include_sample)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="taxshield_client_import_template.xlsx"'
            },
        )
    content = generate_csv_template(include_sample=include_sample)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="taxshield_client_import_template.csv"'
        },
    )


@router.post("/preview")
async def preview_client_migration(
    request: Request,
    ctx: TenantContext = Depends(require_permission("clients:bulk_import")),
    _plan: dict = Depends(require_plan_feature("bulk_migration")),
    current_user: User = Depends(get_current_active_user),
):
    """Parse CSV/XLSX upload or JSON rows, validate PAN/GSTIN/TAN/CIN, and detect duplicates."""
    db = await get_database()
    content_type = (request.headers.get("content-type") or "").lower()

    filename = "clients_import.csv"
    explicit_type = ""
    field_mapping: Optional[Dict[str, str]] = None
    headers: List[str] = []
    raw_rows: List[Dict[str, Any]] = []
    repreview_job_id: Optional[str] = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        raw_mapping = form.get("field_mapping")
        if raw_mapping and str(raw_mapping).strip():
            try:
                parsed_map = json.loads(str(raw_mapping))
                if not isinstance(parsed_map, dict):
                    raise ValueError("field_mapping must be a JSON object")
                field_mapping = {str(k): str(v) for k, v in parsed_map.items()}
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Invalid field_mapping JSON: {exc}") from exc

        csv_text = form.get("csv_text")
        explicit_type = str(form.get("file_type") or "")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read()
            filename = getattr(upload, "filename", None) or str(form.get("filename") or "clients_import.csv")
            file_type = _detect_file_type(filename, raw_bytes, explicit_type)
            try:
                if file_type == "xlsx":
                    headers, raw_rows = parse_xlsx_bytes(raw_bytes)
                else:
                    headers, raw_rows = parse_csv_bytes(raw_bytes)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif csv_text is not None:
            filename = str(form.get("filename") or "clients_import.csv")
            file_type = "csv"
            try:
                headers, raw_rows = parse_csv_bytes(str(csv_text).encode("utf-8"))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        else:
            raise HTTPException(status_code=422, detail="Either file upload or csv_text is required")
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid JSON payload: {exc}") from exc

        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="Request body must be a JSON object")

        if body.get("field_mapping") is not None:
            if not isinstance(body["field_mapping"], dict):
                raise HTTPException(status_code=422, detail="field_mapping must be an object")
            field_mapping = {str(k): str(v) for k, v in body["field_mapping"].items()}

        filename = str(body.get("filename") or "clients_import.csv")
        explicit_type = str(body.get("file_type") or "")
        repreview_job_id = str(body.get("job_id") or "").strip() or None

        if body.get("csv_text") is not None:
            file_type = "csv"
            try:
                headers, raw_rows = parse_csv_bytes(str(body["csv_text"]).encode("utf-8"))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif body.get("rows") is not None:
            if not isinstance(body["rows"], list):
                raise HTTPException(status_code=422, detail="rows must be a list of objects")
            raw_rows = [r for r in body["rows"] if isinstance(r, dict)]
            headers = [str(h) for h in (body.get("headers") or [])]
            file_type = _detect_file_type(filename, b"", explicit_type)
        elif repreview_job_id:
            j_oid = parse_object_id(repreview_job_id, "migration_job")
            existing_job = await db.migration_jobs.find_one(
                {"_id": j_oid, **_org_jobs_query(ctx, current_user)}
            )
            if not existing_job:
                raise HTTPException(status_code=404, detail="Migration job not found")
            if existing_job.get("status") == "CONFIRMED":
                raise HTTPException(status_code=409, detail="Confirmed migration job cannot be re-mapped")
            raw_rows = list(existing_job.get("raw_rows") or [])
            headers = list(existing_job.get("detected_headers") or [])
            filename = existing_job.get("filename") or filename
            file_type = existing_job.get("file_type") or "csv"
        else:
            raise HTTPException(
                status_code=422,
                detail="Provide multipart file upload, csv_text, rows, or job_id to preview",
            )

    if not raw_rows:
        raise HTTPException(status_code=422, detail="No client data rows found in import payload")

    existing_clients = await db.clients.find(_org_clients_query(ctx, current_user)).to_list(None)
    preview = validate_and_preview_rows(
        raw_rows,
        headers=headers,
        field_mapping=field_mapping,
        existing_clients=existing_clients,
    )

    now = datetime.now(timezone.utc)
    job_doc = {
        "organization_id": ctx.organization_id,
        "user_id": current_user.id,
        "filename": filename,
        "file_type": file_type,
        "status": "PREVIEWED",
        "field_mapping": preview["field_mapping"],
        "detected_headers": preview["detected_headers"],
        "total_rows": preview["total_rows"],
        "valid_rows": preview["valid_rows"],
        "duplicate_rows": preview["duplicate_rows"],
        "error_rows": preview["error_rows"],
        "created_count": 0,
        "skipped_duplicates": 0,
        "error_count": preview["error_rows"],
        "errors": preview["errors"],
        "created_client_ids": [],
        "raw_rows": raw_rows,
        "preview_rows": preview["rows"],
        "created_at": now,
        "updated_at": now,
    }
    res = await db.migration_jobs.insert_one(job_doc)
    job_id = str(res.inserted_id)

    return {
        "job_id": job_id,
        "status": "PREVIEWED",
        "filename": filename,
        "file_type": file_type,
        "canonical_headers": CANONICAL_HEADERS,
        "detected_headers": preview["detected_headers"],
        "field_mapping": preview["field_mapping"],
        "total_rows": preview["total_rows"],
        "valid_rows": preview["valid_rows"],
        "duplicate_rows": preview["duplicate_rows"],
        "error_rows": preview["error_rows"],
        "errors": preview["errors"],
        "rows": preview["rows"],
    }


@router.post("/confirm")
async def confirm_client_migration(
    body: dict,
    request: Request,
    ctx: TenantContext = Depends(require_permission("clients:bulk_import")),
    _plan: dict = Depends(require_plan_feature("bulk_migration")),
    current_user: User = Depends(get_current_active_user),
):
    """Commit valid non-duplicate rows into `db.clients`. NEVER overwrites existing records."""
    db = await get_database()
    job_id = str(body.get("job_id") or "").strip()
    if not job_id:
        raise HTTPException(status_code=422, detail="job_id is required")

    job_oid = parse_object_id(job_id, "migration_job")
    job = await db.migration_jobs.find_one({"_id": job_oid, **_org_jobs_query(ctx, current_user)})
    if not job:
        raise HTTPException(status_code=404, detail="Migration job not found")
    if job.get("status") == "CONFIRMED":
        raise HTTPException(status_code=409, detail="Migration job has already been confirmed")

    duplicate_policy = str(body.get("duplicate_policy") or "error").strip().lower()
    if duplicate_policy not in ("error", "skip"):
        raise HTTPException(status_code=422, detail="duplicate_policy must be 'error' or 'skip'")
    skip_duplicates = bool(body.get("skip_duplicates", False)) or (duplicate_policy == "skip")

    # Re-run validation against live db.clients so concurrent inserts are never overwritten
    existing_clients = await db.clients.find(_org_clients_query(ctx, current_user)).to_list(None)
    raw_rows = list(job.get("raw_rows") or [])
    if raw_rows:
        rechecked = validate_and_preview_rows(
            raw_rows,
            headers=job.get("detected_headers") or [],
            field_mapping=body.get("field_mapping") or job.get("field_mapping") or {},
            existing_clients=existing_clients,
        )
        rows = rechecked["rows"]
        all_errors = rechecked["errors"]
    else:
        rows = list(job.get("preview_rows") or [])
        all_errors = list(job.get("errors") or [])

    valid_rows = [r for r in rows if r.get("status") == "VALID"]
    duplicate_rows = [r for r in rows if r.get("status") == "DUPLICATE"]
    error_rows = [r for r in rows if r.get("status") == "ERROR"]

    if duplicate_rows and not skip_duplicates:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "duplicate_clients_detected",
                "message": (
                    f"{len(duplicate_rows)} duplicate client row(s) detected. "
                    "Existing client records are never overwritten. Set skip_duplicates=true to import only new valid rows."
                ),
                "duplicate_rows": len(duplicate_rows),
                "duplicates": [
                    {
                        "row": r.get("row"),
                        "name": (r.get("client") or {}).get("name"),
                        "reasons": r.get("duplicate_reasons") or [],
                    }
                    for r in duplicate_rows
                ],
            },
        )

    # Enforce SaaS plan client limit (both current >= limit AND batch overflow)
    if valid_rows:
        await check_limit(db, current_user.id, "clients", organization_id=ctx.organization_id)
        ent = await entitlement(db, current_user.id, organization_id=ctx.organization_id)
        limit = ent["limits"].get("clients")
        used = ent["usage"].get("clients", 0)
        if limit is not None and (used + len(valid_rows)) > limit:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "plan_limit_reached",
                    "limit": "clients",
                    "plan": ent["plan"],
                    "message": (
                        f"Your {ent['plan_name']} plan allows {limit} clients "
                        f"({used} used; importing {len(valid_rows)} would exceed cap). "
                        "Upgrade to continue — no paid usage was triggered."
                    ),
                },
            )

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    created_ids: List[str] = []

    for r in valid_rows:
        c_doc = dict(r["client"])
        c_doc["user_id"] = current_user.id
        c_doc["organization_id"] = ctx.organization_id
        c_doc["branch_id"] = ctx.branch_id
        c_doc["migration_job_id"] = job_id
        c_doc["created_at"] = c_doc.get("created_at") or now_iso
        c_doc["updated_at"] = now_iso
        ins = await db.clients.insert_one(c_doc)
        created_ids.append(str(ins.inserted_id))

    skipped_duplicates_count = len(duplicate_rows) if skip_duplicates else 0
    error_count = len(error_rows)

    await db.migration_jobs.update_one(
        {"_id": job_oid},
        {
            "$set": {
                "status": "CONFIRMED",
                "created_count": len(created_ids),
                "skipped_duplicates": skipped_duplicates_count,
                "error_count": error_count,
                "errors": all_errors,
                "created_client_ids": created_ids,
                "duplicate_policy": "skip" if skip_duplicates else "error",
                "confirmed_at": now,
                "updated_at": now,
            }
        },
    )

    await log_event(
        "CLIENT_BULK_IMPORTED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"migration_job:{job_id}",
        meta={
            "filename": job.get("filename"),
            "file_type": job.get("file_type"),
            "total_rows": job.get("total_rows", len(rows)),
            "created_count": len(created_ids),
            "skipped_duplicates": skipped_duplicates_count,
            "error_count": error_count,
            "created_client_ids": created_ids,
        },
        request_id=_rid(request),
    )

    return {
        "job_id": job_id,
        "status": "CONFIRMED",
        "filename": job.get("filename"),
        "file_type": job.get("file_type"),
        "total_rows": job.get("total_rows", len(rows)),
        "created_count": len(created_ids),
        "skipped_duplicates": skipped_duplicates_count,
        "error_count": error_count,
        "created_client_ids": created_ids,
        "errors": all_errors,
    }


@router.get("/jobs")
async def list_migration_jobs(
    ctx: TenantContext = Depends(require_permission("clients:read")),
    _plan: dict = Depends(require_plan_feature("bulk_migration")),
    current_user: User = Depends(get_current_active_user),
):
    """List bulk migration history & summaries for the organization."""
    db = await get_database()
    jobs = (
        await db.migration_jobs.find(_org_jobs_query(ctx, current_user))
        .sort("created_at", -1)
        .to_list(100)
    )
    summaries = []
    for j in jobs:
        item = {k: v for k, v in j.items() if k not in ("raw_rows", "preview_rows")}
        summaries.append(_serialize(item))
    return {"jobs": summaries}
