"""TaxShield Professional advanced modules API (Phases 9 & 10).

Mounts under `/api/practice/pro/*`:
- 9.1 DSC & Credential Vault     (`dsc_vault` feature, Enterprise)
- 9.2 ROC/MCA Compliance Tracker (`mca_tracker` feature, Enterprise)
- 9.3 Advance Tax Management     (`advance_tax` feature, Professional)
- 9.4 Document Intelligence      (`doc_intelligence` feature, Professional)
- Phase 10 Client Portal 2.0     (`client_portal` feature, Professional)

Every route enforces backend plan gating + RBAC permission + client ACL +
tenant isolation, and writes audit events for sensitive actions. Vault secrets
are never returned masked-listings, never logged, and raw private-key
material is rejected at write time (see vault_crypto). Document-intelligence
values stay DRAFT_EXTRACTION until a human confirms them. Portal approvals
record an in-app approval only - they are NOT a legally valid e-signature.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from app import commerce
from app import docsintel
from app import pro_modules as PM
from app import vault_crypto
from app.audit import log_event
from app.auth import get_current_active_user
from app.database import get_database
from app.models import User
from app.rbac import (
    TenantContext,
    check_client_access,
    get_tenant_context,
    record_access_log,
    require_permission,
)
from app.validation import check_upload, parse_object_id

router = APIRouter(prefix="/api/practice/pro", tags=["Professional Modules (Phases 9-10)"])


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _rid(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


def _plan_gate(feature: str):
    async def _dep(
        request: Request,
        ctx: TenantContext = Depends(get_tenant_context),
        current_user: User = Depends(get_current_active_user),
    ):
        request.state.organization_id = ctx.organization_id
        return await commerce.require_plan_feature(feature)(request=request, current_user=current_user)

    return _dep


def _org_match(organization_id: Any) -> dict[str, Any]:
    raw = str(organization_id)
    vals: list[Any] = [raw]
    if ObjectId.is_valid(raw):
        vals.append(ObjectId(raw))
    return {"$in": vals}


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


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _audit(request: Request, ctx: TenantContext, action: str, obj: str, meta: Optional[dict] = None):
    await log_event(action, user_id=ctx.user_id, organization_id=ctx.organization_id,
                    obj=obj, meta=meta or {}, request_id=_rid(request))


async def _load_scoped(db, collection: str, doc_id: str, ctx: TenantContext, request: Request,
                       current_user: User, client_id_field: str = "client_id") -> dict[str, Any]:
    oid = parse_object_id(doc_id, collection)
    doc = await getattr(db, collection).find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail=f"{collection} record not found")
    if doc.get("organization_id") is not None and str(doc["organization_id"]) != ctx.organization_id_str:
        await record_access_log(db, organization_id=ctx.organization_id, user_id=ctx.user_id,
                                email=current_user.email, event="ACCESS_DENIED", request=request,
                                meta={"collection": collection, "id": doc_id, "reason": "cross_tenant"})
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization access")
    cid = doc.get(client_id_field)
    if cid:
        await check_client_access(db, ctx, str(cid), request=request, email=current_user.email)
    return doc


# ---------------------------------------------------------------------------
# 9.1 DSC & Credential Vault
# ---------------------------------------------------------------------------

def _vault_public(entry: dict[str, Any]) -> dict[str, Any]:
    exp = PM.parse_date(entry.get("expiry_date"))
    st = PM.expiry_status(exp)
    out = _serialize({k: v for k, v in entry.items() if k not in ("secret_encrypted",)})
    out["expiry_status"] = st["status"]
    out["days_to_expiry"] = st["days_to_expiry"]
    out["reminder_due"] = st["reminder_due"]
    out["has_secret_stored"] = bool(entry.get("secret_encrypted"))
    out["secret_masked"] = entry.get("secret_masked")
    return out


@router.post("/vault", dependencies=[Depends(_plan_gate("dsc_vault"))])
async def create_vault_entry(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("vault:unlock")),
):
    """Store a credential reference. Secret (if any) is Fernet-encrypted,
    masked on read, and raw private-key material is rejected. DSC private
    keys themselves belong on the physical/crypto token - never stored here."""
    db = await get_database()
    label = str(body.get("label") or "").strip()
    if not label:
        raise HTTPException(status_code=422, detail="label is required")
    cred_type = str(body.get("credential_type") or "OTHER_CREDENTIAL").upper()
    if cred_type not in PM.DSC_TYPES:
        raise HTTPException(status_code=422, detail=f"credential_type must be one of {PM.DSC_TYPES}")
    client_id = body.get("client_id")
    if client_id:
        await check_client_access(db, ctx, str(client_id), request=request, email=current_user.email)
    secret = body.get("secret")
    encrypted = None
    masked = None
    if secret:
        try:
            encrypted = vault_crypto.encrypt_secret(str(secret))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        masked = vault_crypto.mask_secret(str(secret))
    expiry_raw = body.get("expiry_date")
    if expiry_raw and PM.parse_date(expiry_raw) is None:
        raise HTTPException(status_code=422, detail="expiry_date must be a valid date")
    entry = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": str(client_id) if client_id else None,
        "label": label,
        "holder_name": body.get("holder_name"),
        "credential_type": cred_type,
        "issuer": body.get("issuer"),
        "serial_no": body.get("serial_no"),
        "expiry_date": expiry_raw,
        "status": "ACTIVE",
        "secret_encrypted": encrypted,
        "secret_masked": masked,
        "created_at": _now(),
        "updated_at": _now(),
    }
    res = await db.dsc_vault.insert_one(entry)
    entry["_id"] = res.inserted_id
    await _audit(request, ctx, "VAULT_ENTRY_CREATED", str(res.inserted_id),
                 {"label": label, "credential_type": cred_type, "has_secret": bool(encrypted)})
    return _vault_public(entry)


@router.get("/vault", dependencies=[Depends(_plan_gate("dsc_vault"))])
async def list_vault(
    request: Request,
    client_id: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("vault:read_masked")),
):
    db = await get_database()
    query: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id), "status": {"$ne": "REVOKED"}}
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
        query["client_id"] = client_id
    elif not ctx.is_firm_wide() and ctx.assigned_client_ids:
        query["$or"] = [{"client_id": {"$in": ctx.assigned_client_ids}}, {"client_id": None}]
    rows = await db.dsc_vault.find(query).sort("expiry_date", 1).to_list(None)
    return {"items": [_vault_public(r) for r in rows], "count": len(rows)}


@router.get("/vault/expiring", dependencies=[Depends(_plan_gate("dsc_vault"))])
async def vault_expiring(
    within_days: int = 90,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("vault:read_masked")),
):
    db = await get_database()
    rows = await db.dsc_vault.find(
        {"organization_id": _org_match(ctx.organization_id), "status": {"$ne": "REVOKED"}}
    ).to_list(None)
    reminders = PM.vault_reminders(rows, within_days=within_days)
    return {"within_days": within_days, "reminders": reminders, "count": len(reminders)}


@router.post("/vault/{entry_id}/reveal", dependencies=[Depends(_plan_gate("dsc_vault"))])
async def reveal_vault_secret(
    entry_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("vault:unlock", require_mfa_if_policy=True)),
):
    """One-time authorized reveal. Audited; the secret is never written to any
    log/audit meta. Most DSC entries hold no secret (token-held keys)."""
    db = await get_database()
    entry = await _load_scoped(db, "dsc_vault", entry_id, ctx, request, current_user)
    if entry.get("status") == "REVOKED":
        raise HTTPException(status_code=422, detail="Vault entry is revoked")
    if not entry.get("secret_encrypted"):
        raise HTTPException(
            status_code=422,
            detail="No secret is stored for this entry. DSC private keys are held on the physical/crypto token and are never stored in TaxShield.",
        )
    try:
        secret = vault_crypto.decrypt_secret(entry["secret_encrypted"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    await _audit(request, ctx, "VAULT_SECRET_REVEALED", entry_id, {"label": entry.get("label")})
    await record_access_log(db, organization_id=ctx.organization_id, user_id=ctx.user_id,
                            email=current_user.email, event="VAULT_SECRET_REVEALED", request=request,
                            meta={"vault_entry_id": entry_id})
    return {"id": entry_id, "label": entry.get("label"), "secret": secret,
            "warning": "Handle this secret securely; it was revealed once and logged."}


@router.delete("/vault/{entry_id}", dependencies=[Depends(_plan_gate("dsc_vault"))])
async def revoke_vault_entry(
    entry_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("vault:unlock")),
):
    db = await get_database()
    entry = await _load_scoped(db, "dsc_vault", entry_id, ctx, request, current_user)
    await db.dsc_vault.update_one(
        {"_id": entry["_id"]},
        {"$set": {"status": "REVOKED", "secret_encrypted": None, "secret_masked": None, "updated_at": _now()}},
    )
    await _audit(request, ctx, "VAULT_ENTRY_REVOKED", entry_id, {"label": entry.get("label")})
    return {"id": entry_id, "status": "REVOKED"}


# ---------------------------------------------------------------------------
# 9.2 ROC / MCA Compliance Tracker
# ---------------------------------------------------------------------------

@router.post("/mca/entities", dependencies=[Depends(_plan_gate("mca_tracker"))])
async def create_mca_entity(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("mca:manage")),
):
    db = await get_database()
    client_id = str(body.get("client_id") or "")
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    errors = PM.validate_directors(body.get("directors") or [])
    cin_err = PM.validate_cin(body.get("cin"))
    if cin_err:
        errors.append(cin_err)
    if not str(body.get("company_name") or "").strip():
        errors.append("company_name is required")
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})
    existing = await db.mca_entities.find_one(
        {"organization_id": _org_match(ctx.organization_id), "client_id": client_id}
    )
    if existing:
        raise HTTPException(status_code=409, detail="MCA profile already exists for this client")
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": client_id,
        "company_name": body.get("company_name"),
        "cin": (str(body["cin"]).strip().upper() if body.get("cin") else None),
        "entity_class": body.get("entity_class") or "COMPANY",
        "incorporation_date": body.get("incorporation_date"),
        "registered_office": body.get("registered_office"),
        "directors": body.get("directors") or [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    res = await db.mca_entities.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "MCA_ENTITY_CREATED", str(res.inserted_id), {"client_id": client_id})
    return _serialize(doc)


@router.get("/mca/entities", dependencies=[Depends(_plan_gate("mca_tracker"))])
async def list_mca_entities(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("mca:manage")),
):
    db = await get_database()
    query: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    if not ctx.is_firm_wide() and ctx.assigned_client_ids:
        query["client_id"] = {"$in": ctx.assigned_client_ids}
    rows = await db.mca_entities.find(query).sort("company_name", 1).to_list(None)
    return {"items": _serialize(rows), "count": len(rows)}


@router.post("/mca/filings", dependencies=[Depends(_plan_gate("mca_tracker"))])
async def create_mca_filing(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("mca:manage")),
):
    db = await get_database()
    client_id = str(body.get("client_id") or "")
    form_code = str(body.get("form_code") or "").upper()
    tpl = PM.checklist_for_form(form_code)
    if not tpl:
        raise HTTPException(status_code=422, detail=f"Unsupported form_code '{form_code}'. Supported: {sorted(PM.MCA_FORM_TEMPLATES)}")
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    due = body.get("due_date")
    if due is not None and PM.parse_date(due) is None:
        raise HTTPException(status_code=422, detail="due_date must be a valid date")
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": client_id,
        "form_code": form_code,
        "title": tpl["title"],
        "category": tpl["category"],
        "provenance": tpl["provenance"],
        "financial_year": body.get("financial_year"),
        "due_date": due,
        "assigned_to": body.get("assigned_to"),
        "reviewer": body.get("reviewer"),
        "checklist": tpl["items"],
        "status": "OPEN",
        "srn": None,
        "filed_date": None,
        "created_at": _now(),
        "updated_at": _now(),
    }
    res = await db.mca_filings.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "MCA_FILING_CREATED", str(res.inserted_id),
                 {"form_code": form_code, "client_id": client_id})
    return _serialize(doc)


@router.get("/mca/filings", dependencies=[Depends(_plan_gate("mca_tracker"))])
async def list_mca_filings(
    client_id: Optional[str] = None,
    request: Request = None,  # type: ignore[assignment]
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("mca:manage")),
):
    db = await get_database()
    query: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
        query["client_id"] = client_id
    elif not ctx.is_firm_wide() and ctx.assigned_client_ids:
        query["client_id"] = {"$in": ctx.assigned_client_ids}
    rows = await db.mca_filings.find(query).sort("due_date", 1).to_list(None)
    today = date.today()
    items = []
    for r in rows:
        item = _serialize(r)
        due = PM.parse_date(r.get("due_date"))
        item["is_overdue"] = bool(due and due < today and r.get("status") == "OPEN")
        items.append(item)
    return {"items": items, "count": len(items)}


@router.patch("/mca/filings/{filing_id}/checklist", dependencies=[Depends(_plan_gate("mca_tracker"))])
async def update_mca_checklist(
    filing_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("mca:manage")),
):
    db = await get_database()
    filing = await _load_scoped(db, "mca_filings", filing_id, ctx, request, current_user)
    if filing.get("status") == "FILED":
        raise HTTPException(status_code=422, detail="Filing already completed")
    try:
        idx = int(body.get("item_index"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="item_index (integer) is required")
    items = filing.get("checklist") or []
    if idx < 0 or idx >= len(items):
        raise HTTPException(status_code=422, detail="item_index out of range")
    items[idx]["done"] = bool(body.get("done"))
    if body.get("note") is not None:
        items[idx]["note"] = str(body["note"])[:500]
    await db.mca_filings.update_one({"_id": filing["_id"]}, {"$set": {"checklist": items, "updated_at": _now()}})
    filing["checklist"] = items
    return _serialize(filing)


@router.post("/mca/filings/{filing_id}/complete", dependencies=[Depends(_plan_gate("mca_tracker"))])
async def complete_mca_filing(
    filing_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("mca:manage")),
):
    db = await get_database()
    filing = await _load_scoped(db, "mca_filings", filing_id, ctx, request, current_user)
    pending = [i for i, it in enumerate(filing.get("checklist") or []) if not it.get("done")]
    if pending:
        raise HTTPException(status_code=422, detail=f"Checklist incomplete: items {pending} not done")
    srn = str(body.get("srn") or "").strip()
    if not srn:
        raise HTTPException(status_code=422, detail="srn is required to record completion")
    await db.mca_filings.update_one(
        {"_id": filing["_id"]},
        {"$set": {"status": "FILED", "srn": srn, "filed_date": body.get("filed_date"), "updated_at": _now()}},
    )
    await _audit(request, ctx, "MCA_FILING_COMPLETED", filing_id, {"form_code": filing.get("form_code"), "srn": srn})
    filing.update({"status": "FILED", "srn": srn, "filed_date": body.get("filed_date")})
    return _serialize(filing)


# ---------------------------------------------------------------------------
# 9.3 Advance Tax Management
# ---------------------------------------------------------------------------

@router.post("/advance-tax/schedules", dependencies=[Depends(_plan_gate("advance_tax"))])
async def create_advance_schedule(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tax:desk")),
):
    db = await get_database()
    client_id = str(body.get("client_id") or "")
    fy = str(body.get("financial_year") or "")
    regime = str(body.get("regime") or "standard").lower()
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    try:
        estimated = float(body.get("estimated_tax"))
        instalments = PM.compute_advance_schedule(estimated, fy, regime)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    existing = await db.advance_tax_schedules.find_one(
        {"organization_id": _org_match(ctx.organization_id), "client_id": client_id, "financial_year": fy}
    )
    if existing:
        raise HTTPException(status_code=409, detail="Advance-tax schedule already exists for this client/FY")
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": client_id,
        "financial_year": fy,
        "regime": regime,
        "estimated_tax": estimated,
        "instalments": instalments,
        "challans": [],
        "created_at": _now(),
        "updated_at": _now(),
    }
    res = await db.advance_tax_schedules.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "ADVANCE_TAX_SCHEDULE_CREATED", str(res.inserted_id),
                 {"client_id": client_id, "financial_year": fy, "estimated_tax": estimated})
    doc["reconciliation"] = PM.reconcile_advance_tax(instalments, [])
    return _serialize(doc)


@router.get("/advance-tax/schedules", dependencies=[Depends(_plan_gate("advance_tax"))])
async def list_advance_schedules(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tax:desk")),
):
    db = await get_database()
    query: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    if not ctx.is_firm_wide() and ctx.assigned_client_ids:
        query["client_id"] = {"$in": ctx.assigned_client_ids}
    rows = await db.advance_tax_schedules.find(query).sort("financial_year", -1).to_list(None)
    items = []
    for r in rows:
        item = _serialize(r)
        item["reconciliation"] = PM.reconcile_advance_tax(r.get("instalments") or [], r.get("challans") or [])
        items.append(item)
    return {"items": items, "count": len(items)}


@router.post("/advance-tax/schedules/{schedule_id}/challans", dependencies=[Depends(_plan_gate("advance_tax"))])
async def add_challan(
    schedule_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("tax:desk")),
):
    db = await get_database()
    sched = await _load_scoped(db, "advance_tax_schedules", schedule_id, ctx, request, current_user)
    errors = PM.validate_challan(body)
    if errors:
        raise HTTPException(status_code=422, detail={"errors": errors})
    challan = {
        "bsr_code": str(body["bsr_code"]).strip(),
        "challan_serial": str(body["challan_serial"]).strip(),
        "date": body.get("date"),
        "amount": float(body["amount"]),
        "minor_head": body.get("minor_head"),
        "section": body.get("section"),
        "recorded_at": _now().isoformat(),
        "recorded_by": str(ctx.user_id),
    }
    challans = list(sched.get("challans") or []) + [challan]
    await db.advance_tax_schedules.update_one(
        {"_id": sched["_id"]}, {"$set": {"challans": challans, "updated_at": _now()}}
    )
    await _audit(request, ctx, "ADVANCE_TAX_CHALLAN_RECORDED", schedule_id,
                 {"amount": challan["amount"], "bsr_code": challan["bsr_code"]})
    return {
        "schedule_id": schedule_id,
        "challan": challan,
        "reconciliation": PM.reconcile_advance_tax(sched.get("instalments") or [], challans),
        "note": "Challan records are manual entries; no bank challan verification integration exists.",
    }


# ---------------------------------------------------------------------------
# 9.4 Document Intelligence
# ---------------------------------------------------------------------------

def _extraction_public(doc: dict[str, Any]) -> dict[str, Any]:
    out = _serialize(doc)
    out.setdefault("authoritative", False)
    return out


def _reject_portal_roles(ctx: TenantContext, what: str = "Document intelligence") -> None:
    """Extraction/confirmation is a staff workflow; portal roles (client/viewer)
    must never run or confirm extractions even though they hold docs:write
    for their own uploads."""
    if ctx.role in ("client", "viewer"):
        raise HTTPException(status_code=403, detail=f"{what} is a firm-staff workflow and is not available to portal roles")


@router.post("/doc-intel/from-text", dependencies=[Depends(_plan_gate("doc_intelligence"))])
async def doc_intel_from_text(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    _reject_portal_roles(ctx)
    db = await get_database()
    client_id = body.get("client_id")
    if client_id:
        await check_client_access(db, ctx, str(client_id), request=request, email=current_user.email)
    filename = str(body.get("filename") or "document.txt")
    text = str(body.get("text") or "")
    if not text.strip():
        raise HTTPException(status_code=422, detail="text is empty; provide extracted text or upload a PDF with a text layer")
    classified = docsintel.classify_document(filename, text_hint=text[:2000])
    extracted = PM.extract_fields_from_text(text, classified.get("document_type", ""))
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": str(client_id) if client_id else None,
        "document_id": body.get("document_id"),
        "filename": filename,
        "document_type": classified.get("document_type"),
        "classification_confidence": classified.get("confidence"),
        "extraction": extracted,
        "status": "DRAFT_EXTRACTION",
        "needs_human_confirmation": True,
        "authoritative": False,
        "corrections": [],
        "confirmed_by": None,
        "confirmed_at": None,
        "created_at": _now(),
        "updated_at": _now(),
    }
    res = await db.doc_extractions.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "DOC_EXTRACTION_CREATED", str(res.inserted_id),
                 {"document_type": doc["document_type"], "field_count": extracted["field_count"]})
    return _extraction_public(doc)


@router.post("/doc-intel/upload", dependencies=[Depends(_plan_gate("doc_intelligence"))])
async def doc_intel_upload(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    _reject_portal_roles(ctx)
    data = await file.read()
    check_upload(file.filename, file.content_type, len(data))
    text, ok = ("", False)
    if (file.filename or "").lower().endswith(".pdf"):
        text, ok = PM.extract_text_from_pdf(data)
    elif (file.content_type or "").startswith("text/") or (file.filename or "").lower().endswith(".txt"):
        text = data.decode("utf-8", errors="ignore")
        ok = bool(text.strip())
    if not ok:
        raise HTTPException(
            status_code=422,
            detail="No readable text layer found. Scanned/image documents need OCR (not faked here); upload a text-layer PDF instead.",
        )
    return await doc_intel_from_text(
        {"filename": file.filename, "text": text}, request, current_user, ctx  # type: ignore[arg-type]
    )


@router.get("/doc-intel", dependencies=[Depends(_plan_gate("doc_intelligence"))])
async def list_doc_extractions(
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:read")),
):
    if ctx.role == "client":
        raise HTTPException(status_code=403, detail="Document intelligence is a firm-staff workflow")
    db = await get_database()
    query: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    if not ctx.is_firm_wide() and ctx.assigned_client_ids:
        query["client_id"] = {"$in": ctx.assigned_client_ids}
    rows = await db.doc_extractions.find(query).sort("created_at", -1).to_list(None)
    return {"items": [_extraction_public(r) for r in rows], "count": len(rows)}


@router.post("/doc-intel/{extraction_id}/confirm", dependencies=[Depends(_plan_gate("doc_intelligence"))])
async def confirm_extraction(
    extraction_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    """Human confirmation is the ONLY path by which extracted values may be
    used downstream. Corrections (extracted vs confirmed) are preserved."""
    _reject_portal_roles(ctx)
    db = await get_database()
    doc = await _load_scoped(db, "doc_extractions", extraction_id, ctx, request, current_user)
    if doc.get("status") == "REJECTED":
        raise HTTPException(status_code=422, detail="Extraction was rejected and cannot be confirmed")
    confirmed_fields = body.get("fields") or (doc.get("extraction") or {}).get("fields") or {}
    if not isinstance(confirmed_fields, dict):
        raise HTTPException(status_code=422, detail="fields must be an object")
    before = (doc.get("extraction") or {}).get("fields") or {}
    corrections = PM.diff_corrections(before, confirmed_fields)
    update = {
        "status": "HUMAN_CONFIRMED",
        "needs_human_confirmation": False,
        "confirmed_fields": _serialize(confirmed_fields),
        "corrections": corrections,
        "confirmed_by": str(ctx.user_id),
        "confirmed_at": _now(),
        "updated_at": _now(),
    }
    await db.doc_extractions.update_one({"_id": doc["_id"]}, {"$set": update})
    await _audit(request, ctx, "DOC_EXTRACTION_CONFIRMED", extraction_id,
                 {"correction_count": len(corrections)})
    doc.update(update)
    return _extraction_public(doc)


@router.post("/doc-intel/{extraction_id}/reject", dependencies=[Depends(_plan_gate("doc_intelligence"))])
async def reject_extraction(
    extraction_id: str,
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    db = await get_database()
    doc = await _load_scoped(db, "doc_extractions", extraction_id, ctx, request, current_user)
    update = {"status": "REJECTED", "reject_reason": str(body.get("reason") or "")[:500], "updated_at": _now()}
    await db.doc_extractions.update_one({"_id": doc["_id"]}, {"$set": update})
    await _audit(request, ctx, "DOC_EXTRACTION_REJECTED", extraction_id, {"reason": update["reject_reason"]})
    doc.update(update)
    return _extraction_public(doc)


# ---------------------------------------------------------------------------
# Phase 10 - Client Portal 2.0 (real, sanitized, client-scoped)
# ---------------------------------------------------------------------------

ESIGN_DISCLAIMER = (
    "This records in-app client approval only. It is NOT a legally valid "
    "electronic signature under the IT Act and must not be represented as one. "
    "Adapter-ready for a compliant e-sign provider integration."
)


async def _resolve_portal_client(db, ctx: TenantContext, current_user: User,
                                 requested_client_id: Optional[str], request: Request) -> dict[str, Any]:
    """Client/viewer: strictly their linked workspace. Staff preview: explicit
    client_id (ACL-checked) or their own linked/first client."""
    query_base: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    client = None
    if ctx.role in ("client", "viewer"):
        target = ctx.client_user_client_id or (ctx.assigned_client_ids[0] if ctx.assigned_client_ids else None)
        if target and ObjectId.is_valid(str(target)):
            client = await db.clients.find_one({**query_base, "_id": ObjectId(str(target))})
        if not client:
            client = await db.clients.find_one({**query_base, "email": current_user.email})
        if not client:
            await record_access_log(db, organization_id=ctx.organization_id, user_id=ctx.user_id,
                                    email=current_user.email, event="ACCESS_DENIED", request=request,
                                    meta={"reason": "unlinked_portal_user"})
            raise HTTPException(status_code=403, detail="Portal account is not linked to a client workspace")
        await check_client_access(db, ctx, str(client["_id"]), request=request, email=current_user.email)
        return client
    # Firm staff preview
    if requested_client_id:
        await check_client_access(db, ctx, requested_client_id, request=request, email=current_user.email)
        if ObjectId.is_valid(requested_client_id):
            client = await db.clients.find_one({**query_base, "_id": ObjectId(requested_client_id)})
        if not client:
            raise HTTPException(status_code=404, detail="Client not found")
        return client
    client = await db.clients.find_one({**query_base, "email": current_user.email})
    if not client:
        client = await db.clients.find_one(query_base)
    if not client:
        raise HTTPException(status_code=404, detail="No client workspace available for preview")
    return client


def _portal_invoice_view(inv: dict[str, Any]) -> dict[str, Any]:
    keep = ("invoice_number", "total_amount", "amount_due", "paid_amount", "status",
            "due_date", "issued_date", "currency")
    out = {k: inv.get(k) for k in keep if k in inv}
    out["id"] = str(inv.get("_id"))
    return _serialize(out)


@router.get("/portal/dashboard", dependencies=[Depends(_plan_gate("client_portal"))])
async def portal_dashboard(
    request: Request,
    client_id: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("portal:access")),
):
    db = await get_database()
    client = await _resolve_portal_client(db, ctx, current_user, client_id, request)
    cid = str(client["_id"])
    org = _org_match(ctx.organization_id)
    doc_requests = await db.doc_requests.find(
        {"organization_id": org, "client_id": cid, "status": "requested"}).to_list(None)
    tasks = await db.tasks.find({"organization_id": org, "client_id": cid}).to_list(None)
    invoices = await db.practice_invoices.find(
        {"organization_id": org, "client_id": cid, "status": {"$in": ["ISSUED", "PARTIAL"]}}).to_list(None)
    letters = await db.engagement_letters.find(
        {"organization_id": org, "client_id": cid, "status": "PENDING_APPROVAL"}).to_list(None)
    reports = await db.delivered_reports.find({"organization_id": org, "client_id": cid}).to_list(None)
    comms = await db.communication_logs.find(
        {"organization_id": org, "client_id": cid}).sort("created_at", -1).limit(10).to_list(None)
    comments = await db.portal_comments.find(
        {"organization_id": org, "client_id": cid}).sort("created_at", -1).limit(20).to_list(None)

    today = date.today()
    upcoming, overdue = [], []
    for t in tasks:
        if str(t.get("status") or "").upper() in ("COMPLETED", "DONE", "FILED", "CLOSED"):
            continue
        due = PM.parse_date(t.get("due_date"))
        view = {
            "id": str(t.get("_id")), "title": t.get("title") or t.get("task_type"),
            "status": t.get("status"), "due_date": t.get("due_date"),
        }
        if due and due < today:
            overdue.append(view)
        else:
            upcoming.append(view)
    upcoming.sort(key=lambda x: str(x["due_date"] or "9999-12-31"))

    return PM.sanitize_client_view({
        "client_id": cid,
        "client_name": client.get("name"),
        "assigned_ca": client.get("responsible_partner") or client.get("assigned_ca"),
        "pending_document_requests": _serialize(doc_requests),
        "compliance": {
            "upcoming": upcoming[:10],
            "overdue": overdue[:10],
            "note": "Live status derived from assigned compliance tasks; not a filing-status assertion.",
        },
        "open_invoices": [_portal_invoice_view(i) for i in invoices],
        "pending_engagement_letters": _serialize(letters),
        "delivered_reports": _serialize(reports),
        "recent_communications": _serialize(comms),
        "comments": _serialize(comments),
    })


@router.post("/portal/doc-requests", dependencies=[Depends(_plan_gate("client_portal"))])
async def create_doc_request(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    if ctx.role == "client":
        raise HTTPException(status_code=403, detail="Clients cannot create document requests")
    db = await get_database()
    client_id = str(body.get("client_id") or "")
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": client_id,
        "title": body.get("title"),
        "description": body.get("description"),
        "due_date": body.get("due_date"),
        "status": "requested",
        "created_at": _now(),
    }
    res = await db.doc_requests.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "PORTAL_DOC_REQUEST_CREATED", str(res.inserted_id), {"client_id": client_id})
    return _serialize(doc)


@router.post("/portal/uploads", dependencies=[Depends(_plan_gate("client_portal"))])
async def portal_upload(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("portal:access")),
):
    """Record a client document upload (metadata only; bytes go through the
    existing secure document store in the client-accounting surface)."""
    db = await get_database()
    client = await _resolve_portal_client(db, ctx, current_user, body.get("client_id"), request)
    cid = str(client["_id"])
    filename = str(body.get("filename") or "").strip()
    if not filename:
        raise HTTPException(status_code=422, detail="filename is required")
    check_upload(filename, body.get("mime_type") or "application/pdf",
                 int(body.get("size_bytes") or 1))
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": cid,
        "doc_request_id": body.get("doc_request_id"),
        "filename": filename,
        "mime_type": body.get("mime_type"),
        "size_bytes": body.get("size_bytes"),
        "status": "RECEIVED",
        "created_at": _now(),
    }
    res = await db.portal_uploads.insert_one(doc)
    doc["_id"] = res.inserted_id
    if body.get("doc_request_id") and ObjectId.is_valid(str(body["doc_request_id"])):
        await db.doc_requests.update_one(
            {"_id": ObjectId(str(body["doc_request_id"])), "client_id": cid},
            {"$set": {"status": "received", "updated_at": _now()}},
        )
    await _audit(request, ctx, "PORTAL_DOCUMENT_RECEIVED", str(res.inserted_id), {"client_id": cid})
    return _serialize(doc)


@router.post("/portal/uploads/file", dependencies=[Depends(_plan_gate("client_portal"))])
async def portal_upload_file(
    request: Request,
    file: UploadFile = File(...),
    doc_request_id: Optional[str] = None,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("portal:access")),
):
    """Real byte upload for client document requests (same on-disk store and
    sanitization as the accounting documents surface)."""
    from pathlib import Path

    db = await get_database()
    client = await _resolve_portal_client(db, ctx, current_user, None, request)
    cid = str(client["_id"])
    data = await file.read()
    check_upload(file.filename, file.content_type, len(data))
    upload_dir = Path(__file__).resolve().parent.parent / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(file.filename or "upload").name
    for ch in '<>:"/\\|?*':
        safe_name = safe_name.replace(ch, "_")
    safe_name = safe_name.strip() or "upload"
    stored_path = upload_dir / f"portal_{ctx.user_id}_{safe_name}"
    stored_path.write_bytes(data)
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": cid,
        "doc_request_id": doc_request_id,
        "filename": safe_name,
        "mime_type": file.content_type,
        "size_bytes": len(data),
        "stored_path": str(stored_path),
        "status": "RECEIVED",
        "created_at": _now(),
    }
    res = await db.portal_uploads.insert_one(doc)
    doc["_id"] = res.inserted_id
    if doc_request_id and ObjectId.is_valid(doc_request_id):
        await db.doc_requests.update_one(
            {"_id": ObjectId(doc_request_id), "client_id": cid},
            {"$set": {"status": "received", "updated_at": _now()}},
        )
    await _audit(request, ctx, "PORTAL_DOCUMENT_RECEIVED", str(res.inserted_id), {"client_id": cid})
    return _serialize({k: v for k, v in doc.items() if k != "stored_path"})


@router.post("/portal/engagement-letters", dependencies=[Depends(_plan_gate("client_portal"))])
async def create_engagement_letter(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    if ctx.role == "client":
        raise HTTPException(status_code=403, detail="Clients cannot issue engagement letters")
    db = await get_database()
    client_id = str(body.get("client_id") or "")
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": client_id,
        "title": body.get("title") or "Engagement Letter",
        "summary": body.get("summary"),
        "status": "PENDING_APPROVAL",
        "esign": {
            "adapter_ready": True,
            "legally_valid_signature": False,
            "disclaimer": ESIGN_DISCLAIMER,
        },
        "created_at": _now(),
    }
    res = await db.engagement_letters.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "ENGAGEMENT_LETTER_ISSUED", str(res.inserted_id), {"client_id": client_id})
    return _serialize(doc)


@router.post("/portal/engagement-letters/{letter_id}/approve", dependencies=[Depends(_plan_gate("client_portal"))])
async def approve_engagement_letter(
    letter_id: str,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("portal:access")),
):
    db = await get_database()
    client = await _resolve_portal_client(db, ctx, current_user, None, request)
    oid = parse_object_id(letter_id, "engagement letter")
    letter = await db.engagement_letters.find_one(
        {"_id": oid, "organization_id": _org_match(ctx.organization_id), "client_id": str(client["_id"])})
    if not letter:
        raise HTTPException(status_code=404, detail="Engagement letter not found for this client")
    if letter.get("status") == "APPROVAL_RECORDED":
        raise HTTPException(status_code=422, detail="Approval already recorded")
    update = {
        "status": "APPROVAL_RECORDED",
        "approved_by": str(ctx.user_id),
        "approved_at": _now(),
        "approval_scope": "IN_APP_CONFIRMATION_ONLY_NOT_LEGAL_ESIGNATURE",
    }
    await db.engagement_letters.update_one({"_id": oid}, {"$set": update})
    await _audit(request, ctx, "ENGAGEMENT_LETTER_APPROVAL_RECORDED", letter_id,
                 {"approval_scope": update["approval_scope"]})
    letter.update(update)
    out = _serialize(letter)
    out["esign_disclaimer"] = ESIGN_DISCLAIMER
    return out


@router.post("/portal/reports", dependencies=[Depends(_plan_gate("client_portal"))])
async def deliver_report(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("docs:write")),
):
    if ctx.role == "client":
        raise HTTPException(status_code=403, detail="Clients cannot deliver reports")
    db = await get_database()
    client_id = str(body.get("client_id") or "")
    if not client_id:
        raise HTTPException(status_code=422, detail="client_id is required")
    await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "client_id": client_id,
        "title": body.get("title"),
        "report_type": body.get("report_type"),
        "reference": body.get("reference"),
        "status": "DELIVERED",
        "delivered_at": _now(),
    }
    res = await db.delivered_reports.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "PORTAL_REPORT_DELIVERED", str(res.inserted_id), {"client_id": client_id})
    return _serialize(doc)


@router.post("/portal/comments", dependencies=[Depends(_plan_gate("client_portal"))])
async def create_portal_comment(
    body: dict,
    request: Request,
    current_user: User = Depends(get_current_active_user),
    ctx: TenantContext = Depends(require_permission("portal:access")),
):
    db = await get_database()
    client = await _resolve_portal_client(db, ctx, current_user, body.get("client_id"), request)
    text = str(body.get("body") or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="body is required")
    doc = {
        "organization_id": ctx.organization_id,
        "user_id": ctx.user_id,
        "author_name": current_user.name,
        "author_role": ctx.role,
        "client_id": str(client["_id"]),
        "body": text[:4000],
        "created_at": _now(),
    }
    res = await db.portal_comments.insert_one(doc)
    doc["_id"] = res.inserted_id
    await _audit(request, ctx, "PORTAL_COMMENT_CREATED", str(res.inserted_id), {"client_id": doc["client_id"]})
    return PM.sanitize_client_view(_serialize(doc))
