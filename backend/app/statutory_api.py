"""Tax Return & Statutory File Preparation API Router (Phase 8).

Mounts under `/api/practice/statutory/*`.
Enforces:
- SaaS plan gating (`statutory_exports` via `commerce.require_plan_feature`)
- Granular RBAC (`statutory:export` + domain permission `gst:desk`/`tds:desk`/`tax:desk`)
- Client-level ACL (`check_client_access`) & cross-tenant isolation
- Immutable audit trail (`STATUTORY_EXPORT_GENERATED`)
- Deterministic preparation only (zero AI/LLM calls, explicit draft disclaimer)
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response

from app import commerce
from app import statutory_export as SE
from app.accounting import trial_balance as compute_trial_balance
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

router = APIRouter(prefix="/api/practice/statutory", tags=["Statutory File Preparation"])


def _rid(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


async def _require_statutory_plan(
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    current_user: User = Depends(get_current_active_user),
):
    request.state.organization_id = ctx.organization_id
    dep = commerce.require_plan_feature("statutory_exports")
    return await dep(request=request, current_user=current_user)


def _org_match(organization_id: Any) -> dict[str, Any]:
    raw_str = str(organization_id)
    vals: list[Any] = [raw_str]
    if ObjectId.is_valid(raw_str):
        vals.append(ObjectId(raw_str))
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


def _required_domain_perm(export_type: str) -> str:
    et = (export_type or "").strip().upper()
    if et in SE.GST_EXPORT_TYPES:
        return "gst:desk"
    if et in SE.TDS_EXPORT_TYPES:
        return "tds:desk"
    return "tax:desk"


async def _enforce_domain_permission(
    db,
    ctx: TenantContext,
    current_user: User,
    export_type: str,
    request: Request,
) -> None:
    perm = _required_domain_perm(export_type)
    if not ctx.has_permission(perm):
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=current_user.email,
            event="ACCESS_DENIED",
            request=request,
            meta={"permission": perm, "export_type": export_type, "role": ctx.role},
        )
        await log_event(
            "ACCESS_DENIED",
            user_id=ctx.user_id,
            organization_id=ctx.organization_id,
            obj=f"statutory:{export_type}",
            meta={"permission": perm, "role": ctx.role},
            request_id=_rid(request),
        )
        raise HTTPException(
            status_code=403,
            detail=f"Forbidden: role '{ctx.role}' lacks permission '{perm}' for {export_type}",
        )


def _permitted_export_types(ctx: TenantContext) -> list[str]:
    allowed: list[str] = []
    for et in SE.EXPORT_TYPES:
        if ctx.has_permission(_required_domain_perm(et)):
            allowed.append(et)
    return allowed


async def _hydrate_source_context(
    db,
    ctx: TenantContext,
    current_user: User,
    export_type: str,
    client_id: Optional[str],
    data: dict[str, Any],
) -> tuple[Optional[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Pull deterministic client & ledger/invoice/TDS references when omitted in input."""
    enriched = dict(data)
    client_doc: Optional[dict[str, Any]] = None
    source_refs: dict[str, Any] = {}

    if client_id:
        oid = parse_object_id(client_id, "client")
        client_doc = await db.clients.find_one({"_id": oid})
        if not client_doc:
            raise HTTPException(status_code=404, detail="Client not found")
        source_refs["client_id"] = str(client_doc["_id"])
        source_refs["client_name"] = client_doc.get("name", "")
        if client_doc.get("pan") and not enriched.get("pan"):
            enriched["pan"] = client_doc["pan"]
        if client_doc.get("gstin") and not enriched.get("gstin"):
            enriched["gstin"] = client_doc["gstin"]
        if client_doc.get("tan") and not enriched.get("tan"):
            enriched["tan"] = client_doc["tan"]
        if client_doc.get("entity_type") and not enriched.get("entity_type"):
            enriched["entity_type"] = client_doc["entity_type"]

    scope_q: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    if client_id:
        scope_q["client_id"] = client_id
    else:
        scope_q["user_id"] = current_user.id

    et = export_type.upper()

    if et in ("GSTR1_JSON", "GSTR3B_JSON", "GSTR9_SUMMARY"):
        inv_q: dict[str, Any] = {"client_id": client_id} if client_id else {"user_id": current_user.id}
        invoices = await db.invoices.find(inv_q).to_list(200)
        sale_invoices = [i for i in invoices if i.get("kind", "sale") == "sale" and i.get("status") != "cancelled"]
        purchase_invoices = [i for i in invoices if i.get("kind") == "purchase" and i.get("status") != "cancelled"]
        source_refs["sale_invoice_ids"] = [str(i["_id"]) for i in sale_invoices[:50]]
        source_refs["purchase_invoice_ids"] = [str(i["_id"]) for i in purchase_invoices[:50]]

        if et == "GSTR1_JSON" and "invoices" not in enriched and sale_invoices:
            mapped_invs = []
            for inv in sale_invoices:
                mapped_items = []
                for it in inv.get("items", []):
                    txv = float(it.get("taxable_value", float(it.get("qty", 1)) * float(it.get("rate", 0))))
                    rt = float(it.get("gst_rate", 0))
                    tax_total = round(txv * rt / 100.0, 2)
                    inter = bool(inv.get("inter_state", False))
                    mapped_items.append(
                        {
                            "hsn": it.get("hsn", "998314"),
                            "taxable_value": txv,
                            "gst_rate": rt,
                            "cgst": 0.0 if inter else round(tax_total / 2.0, 2),
                            "sgst": 0.0 if inter else round(tax_total - round(tax_total / 2.0, 2), 2),
                            "igst": tax_total if inter else 0.0,
                            "qty": float(it.get("qty", 1)),
                        }
                    )
                if not mapped_items:
                    txv = float(inv.get("taxable_value", 0))
                    ttax = float(inv.get("total_tax", 0))
                    inter = bool(inv.get("inter_state", False))
                    mapped_items.append(
                        {
                            "hsn": "998314",
                            "taxable_value": txv,
                            "gst_rate": round((ttax / txv * 100.0), 2) if txv > 0 else 0.0,
                            "cgst": 0.0 if inter else round(ttax / 2.0, 2),
                            "sgst": 0.0 if inter else round(ttax - round(ttax / 2.0, 2), 2),
                            "igst": ttax if inter else 0.0,
                            "qty": 1,
                        }
                    )
                inv_dt = inv.get("date")
                if isinstance(inv_dt, datetime):
                    inv_dt = inv_dt.strftime("%Y-%m-%d")
                mapped_invs.append(
                    {
                        "invoice_number": inv.get("number") or str(inv["_id"]),
                        "invoice_date": str(inv_dt or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10],
                        "buyer_gstin": inv.get("buyer_gstin") or inv.get("customer_gstin") or "",
                        "items": mapped_items,
                    }
                )
            enriched["invoices"] = mapped_invs

        if et == "GSTR3B_JSON" and "sup_details" not in enriched and "outward_taxable" not in enriched and "outward_taxable_value" not in enriched:
            out_txval = round(sum(float(i.get("taxable_value", 0)) for i in sale_invoices), 2)
            out_tax = round(sum(float(i.get("total_tax", 0)) for i in sale_invoices), 2)
            in_tax = round(sum(float(i.get("total_tax", 0)) for i in purchase_invoices), 2)
            if out_txval > 0 or out_tax > 0 or in_tax > 0:
                enriched["outward_taxable_value"] = out_txval
                enriched["outward_cgst"] = round(out_tax / 2.0, 2)
                enriched["outward_sgst"] = round(out_tax - round(out_tax / 2.0, 2), 2)
                enriched["itc_cgst"] = round(in_tax / 2.0, 2)
                enriched["itc_sgst"] = round(in_tax - round(in_tax / 2.0, 2), 2)

    if et in ("TDS_FVU", "FORM_3CD_WORKPAPER"):
        tds_q: dict[str, Any] = {"client_id": client_id} if client_id else {"user_id": current_user.id}
        tds_rows = await db.tds_records.find(tds_q).to_list(200)
        source_refs["tds_record_ids"] = [str(r["_id"]) for r in tds_rows[:50]]
        if et == "TDS_FVU" and not enriched.get("deductees") and tds_rows:
            enriched["deductees"] = [
                {
                    "pan": r.get("pan") or "PANNOTAVBL",
                    "name": r.get("deductee") or "Deductee",
                    "section": r.get("section") or "194J",
                    "amount_paid": float(r.get("amount", 0)),
                    "tds_deducted": float(r.get("tds", 0)),
                    "rate": float(r.get("rate") or 0),
                }
                for r in tds_rows
            ]
        if et == "FORM_3CD_WORKPAPER":
            if "tds_total_deducted" not in enriched and tds_rows:
                enriched["tds_total_deducted"] = round(sum(float(r.get("tds", 0)) for r in tds_rows), 2)
                enriched["tds_total_deposited"] = round(
                    sum(float(r.get("tds", 0)) for r in tds_rows if r.get("status") == "paid"), 2
                )
            # Optional closing inventory value from accounting ledger 1300 if not passed
            if "closing_inventory_value" not in enriched:
                acct_q = {"user_id": current_user.id}
                accounts = await db.accounts.find(acct_q).to_list(None)
                journals = await db.journals.find(
                    {"client_id": client_id} if client_id else {"user_id": current_user.id}
                ).to_list(500)
                if accounts and journals:
                    tb = compute_trial_balance(accounts, journals)
                    inv_row = next((row for row in tb.get("rows", []) if row.get("code") == "1300"), None)
                    if inv_row:
                        bal = round(max(0.0, float(inv_row.get("debit", 0)) - float(inv_row.get("credit", 0))), 2)
                        enriched["closing_inventory_value"] = bal
                        enriched.setdefault("inventory_source", "Accounting Ledger 1300 (Inventory)")
                source_refs["journal_count"] = len(journals)

    if et == "ITR_JSON":
        has_income_inputs = any(
            k in enriched for k in ("salary", "salary_income", "house_property", "business_income", "business_profit", "other_sources", "presumptive_turnover")
        )
        if not has_income_inputs:
            txs = await db.transactions.find({"user_id": current_user.id, "transaction_type": "income"}).to_list(500)
            deds = await db.deductions.find({"user_id": current_user.id}).to_list(200)
            pays = await db.tax_payments.find({"user_id": current_user.id}).to_list(200)
            if txs:
                enriched["salary"] = round(sum(float(t.get("amount", 0)) for t in txs if str(t.get("category")) == "salary"), 2)
                enriched["business_income"] = round(
                    sum(float(t.get("amount", 0)) for t in txs if str(t.get("category")) in ("business", "freelance")), 2
                )
                enriched["house_property"] = round(sum(float(t.get("amount", 0)) for t in txs if str(t.get("category")) == "rental"), 2)
                enriched["other_sources"] = round(
                    sum(
                        float(t.get("amount", 0))
                        for t in txs
                        if str(t.get("category")) not in ("salary", "business", "freelance", "rental")
                    ),
                    2,
                )
                enriched.setdefault(
                    "tds_paid",
                    round(sum(float(t.get("tax_deducted", 0)) for t in txs), 2),
                )
                source_refs["transaction_ids"] = [str(t["_id"]) for t in txs[:50]]
            if deds and "deductions" not in enriched:
                enriched["deductions"] = round(
                    sum(
                        float(d.get("amount", 0))
                        for d in deds
                        if str(d.get("verification_status")) in ("complete", "VerificationStatus.COMPLETE")
                    ),
                    2,
                )
                source_refs["deduction_ids"] = [str(d["_id"]) for d in deds[:50]]
            if pays and "advance_tax_paid" not in enriched:
                enriched["advance_tax_paid"] = round(sum(float(p.get("amount", 0)) for p in pays), 2)
                source_refs["tax_payment_ids"] = [str(p["_id"]) for p in pays[:50]]

    return client_doc, enriched, source_refs


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("/generate")
async def generate_export(
    body: dict[str, Any],
    request: Request,
    _plan: dict = Depends(_require_statutory_plan),
    ctx: TenantContext = Depends(require_permission("statutory:export")),
    current_user: User = Depends(get_current_active_user),
):
    export_type = str(body.get("export_type") or "").strip().upper()
    if export_type not in SE.EXPORT_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported export_type {export_type!r}. Allowed: {', '.join(SE.EXPORT_TYPES)}",
        )

    db = await get_database()
    await _enforce_domain_permission(db, ctx, current_user, export_type, request)

    client_id = body.get("client_id")
    if client_id is not None:
        client_id = str(client_id).strip() or None
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)
    elif not ctx.is_firm_wide() and ctx.client_user_client_id:
        client_id = ctx.client_user_client_id

    raw_data = dict(body.get("data") or {})
    for top_key in (
        "financial_year",
        "tax_period",
        "assessment_year",
        "pan",
        "gstin",
        "tan",
        "regime",
        "itr_form",
        "form_type",
        "quarter",
        "fp",
        "ret_period",
        "closing_inventory_value",
    ):
        if top_key in body and top_key not in raw_data and body[top_key] is not None:
            raw_data[top_key] = body[top_key]

    client_doc, enriched_data, source_refs = await _hydrate_source_context(
        db, ctx, current_user, export_type, client_id, raw_data
    )

    result = SE.generate_statutory_export(
        export_type,
        enriched_data,
        client=client_doc,
        source_refs=source_refs,
    )

    now = datetime.now(timezone.utc)
    record = {
        "organization_id": ctx.organization_id,
        "client_id": client_id or "",
        "client_name": (client_doc or {}).get("name") or enriched_data.get("assessee_name") or "",
        "user_id": current_user.id,
        "export_type": result["export_type"],
        "financial_year": result["financial_year"],
        "tax_period": result["tax_period"],
        "schema_version": result["schema_version"],
        "file_format": result["file_format"],
        "validation_passed": result["validation_passed"],
        "validation_status": result["validation_status"],
        "validation_errors": result["validation_errors"],
        "source_refs": result["source_refs"],
        "payload": result["payload"],
        "disclaimer": result["disclaimer"],
        "created_at": now,
    }
    res = await db.statutory_exports.insert_one(record)
    record["_id"] = res.inserted_id

    await log_event(
        "STATUTORY_EXPORT_GENERATED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=export_type,
        meta={
            "export_id": str(res.inserted_id),
            "client_id": client_id or "",
            "financial_year": result["financial_year"],
            "tax_period": result["tax_period"],
            "validation_passed": result["validation_passed"],
        },
        request_id=_rid(request),
    )

    return _serialize(record)


@router.get("/history")
async def list_export_history(
    request: Request,
    client_id: Optional[str] = None,
    financial_year: Optional[str] = None,
    tax_period: Optional[str] = None,
    export_type: Optional[str] = None,
    skip: Optional[int] = None,
    limit: Optional[int] = None,
    _plan: dict = Depends(_require_statutory_plan),
    ctx: TenantContext = Depends(require_permission("statutory:export")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)

    q: dict[str, Any] = {"organization_id": _org_match(ctx.organization_id)}
    if client_id:
        q["client_id"] = client_id
    elif not ctx.is_firm_wide():
        q["client_id"] = {"$in": ctx.assigned_client_ids}

    if financial_year:
        q["financial_year"] = financial_year
    if tax_period:
        q["tax_period"] = tax_period
    if export_type:
        et = export_type.strip().upper()
        await _enforce_domain_permission(db, ctx, current_user, et, request)
        q["export_type"] = et
    else:
        q["export_type"] = {"$in": _permitted_export_types(ctx)}

    rows = await db.statutory_exports.find(q).sort("created_at", -1).to_list(None)
    items = []
    for row in paginate(rows, skip, limit):
        d = _serialize(row)
        d.pop("payload", None)  # keep history listing lightweight
        items.append(d)
    return {"items": items, "count": len(items)}


async def _load_export_or_404(
    db,
    export_id: str,
    ctx: TenantContext,
    current_user: User,
    request: Request,
) -> dict[str, Any]:
    oid = parse_object_id(export_id, "statutory_export")
    doc = await db.statutory_exports.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Statutory export not found")
    if doc.get("organization_id") is not None and str(doc["organization_id"]) != ctx.organization_id_str:
        await record_access_log(
            db,
            organization_id=ctx.organization_id,
            user_id=ctx.user_id,
            email=current_user.email,
            event="ACCESS_DENIED",
            request=request,
            meta={"export_id": export_id, "reason": "cross_tenant"},
        )
        raise HTTPException(status_code=403, detail="Forbidden: cross-organization statutory export access")
    if doc.get("client_id"):
        await check_client_access(db, ctx, str(doc["client_id"]), request=request, email=current_user.email)
    await _enforce_domain_permission(db, ctx, current_user, doc.get("export_type", ""), request)
    return doc


@router.get("/{export_id}")
async def get_export_detail(
    export_id: str,
    request: Request,
    _plan: dict = Depends(_require_statutory_plan),
    ctx: TenantContext = Depends(require_permission("statutory:export")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    doc = await _load_export_or_404(db, export_id, ctx, current_user, request)
    return _serialize(doc)


@router.get("/{export_id}/download")
async def download_export_file(
    export_id: str,
    request: Request,
    _plan: dict = Depends(_require_statutory_plan),
    ctx: TenantContext = Depends(require_permission("statutory:export")),
    current_user: User = Depends(get_current_active_user),
):
    db = await get_database()
    doc = await _load_export_or_404(db, export_id, ctx, current_user, request)
    if not doc.get("validation_passed"):
        raise HTTPException(
            status_code=422,
            detail={
                "error": "validation_failed",
                "message": "Cannot download statutory file while pre-export validation errors remain unresolved.",
                "validation_errors": doc.get("validation_errors", []),
            },
        )

    et = doc.get("export_type", "STATUTORY")
    fy = re.sub(r"[^A-Za-z0-9_-]", "", str(doc.get("financial_year", "")))
    tp = re.sub(r"[^A-Za-z0-9_-]", "", str(doc.get("tax_period", "")))
    payload = doc.get("payload") or {}

    if et == "TDS_FVU":
        form_t = re.sub(r"[^A-Za-z0-9_-]", "", str(payload.get("form_type", "26Q")))
        filename = f"TDS_FVU_{form_t}_{fy}_{tp}.txt"
        content = payload.get("fvu_text") or ""
        return PlainTextResponse(
            content=content,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    filename = f"{et}_{fy}_{tp}.json"
    return Response(
        content=json.dumps(payload, indent=2, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
