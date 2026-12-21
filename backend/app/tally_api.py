"""Tally Companion API Router (Phase 3 Round-Trip XML Interoperability).

Mounts under `/api/practice/tally/*`.
Provides preview, confirm/import, export, job history, rollback recovery, and
reconciliation endpoints gated via RBAC (`tally:sync`), client-level ACLs, and
SaaS plan features (`tally_import`, `tally_export`).

Positioning: TaxShield is a Tally Companion (file-based XML exchange and
reconciliation), NOT a live TallyPrime ODBC/server sync.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request

from app.accounting import COA, COA_SEED, trial_balance as compute_trial_balance
from app.audit import log_event
from app.auth import get_current_active_user
from app.commerce import require_plan_feature
from app.database import get_database
from app.models import User
from app.rbac import TenantContext, check_client_access, require_permission
from app.tally_import import (
    TALLY_XML_FORMAT_INFO,
    export_to_tally_xml,
    get_coa_options,
    import_tally_xml,
    parse_tally_xml,
    reconcile_tally_vs_books,
)
from app.validation import parse_object_id

router = APIRouter(prefix="/api/practice/tally", tags=["Tally Companion"])

_FATAL_XML_ERROR_CODES = {
    "XML_EMPTY",
    "XML_TOO_LARGE",
    "UNSAFE_XML_XXE",
    "MALFORMED_XML",
    "UNSUPPORTED_XML_STRUCTURE",
}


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


async def _resolve_client(db, ctx: TenantContext, current_user: User, client_id: str, request: Request) -> dict:
    if not client_id or not str(client_id).strip():
        raise HTTPException(status_code=422, detail="client_id is required")
    cid_str = str(client_id).strip()
    cid_oid = parse_object_id(cid_str, "client")
    await check_client_access(db, ctx, cid_str, request=request, email=current_user.email)
    client = await db.clients.find_one(
        {
            "_id": cid_oid,
            "$or": [
                {"organization_id": ctx.organization_id},
                {"organization_id": ctx.organization_id_str},
                {"user_id": current_user.id},
            ],
        }
    )
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


async def _ensure_base_coa(db, user_id: Any, org_id: Any) -> None:
    now = datetime.now(timezone.utc)
    for code, name, acct_type, cashflow in COA_SEED:
        await db.accounts.update_one(
            {"user_id": user_id, "code": code},
            {
                "$setOnInsert": {
                    "user_id": user_id,
                    "organization_id": org_id,
                    "code": code,
                    "name": name,
                    "type": acct_type,
                    "cashflow": cashflow,
                    "active": True,
                    "tally_ledgers": [],
                    "created_at": now,
                }
            },
            upsert=True,
        )


async def _load_existing_accounts_and_journals(db, ctx: TenantContext, current_user: User, client_id: str):
    accounts = await db.accounts.find(
        {"$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}]}
    ).to_list(None)
    journals = await db.journals.find(
        {
            "client_id": client_id,
            "$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}],
        }
    ).to_list(None)
    return accounts, journals


def _compute_books_trial_balance(accounts: List[dict], journals: List[dict]) -> dict:
    # Ensure standard COA codes referenced by journals exist in accounts view even if not seeded yet
    by_code: Dict[str, dict] = {
        a["code"]: {"code": a["code"], "name": a["name"], "type": a["type"]}
        for a in accounts
        if a.get("code")
    }
    for j in journals:
        for ln in j.get("lines", []) or []:
            code = ln.get("account_code")
            if code and code not in by_code:
                coa_meta = COA.get(code)
                by_code[code] = {
                    "code": code,
                    "name": ln.get("account_name") or (coa_meta["name"] if coa_meta else code),
                    "type": coa_meta["type"] if coa_meta else "expense",
                }
    return compute_trial_balance(list(by_code.values()), journals)


@router.post("/preview")
async def preview_tally_import(
    body: dict,
    request: Request,
    ctx: TenantContext = Depends(require_permission("tally:sync")),
    _plan: dict = Depends(require_plan_feature("tally_import")),
    current_user: User = Depends(get_current_active_user),
):
    """Parse & validate Tally XML (with XXE/size guard, duplicate check, COA mapping) and create a PREVIEWED job."""
    db = await get_database()
    client_id = str(body.get("client_id") or "").strip()
    xml_content = body.get("xml_content") or ""
    ledger_mappings = body.get("ledger_mappings") or {}
    voucher_type_mappings = body.get("voucher_type_mappings") or {}
    strict_ledgers = bool(body.get("strict_ledgers", False))

    await _resolve_client(db, ctx, current_user, client_id, request)

    if not isinstance(ledger_mappings, dict) or not isinstance(voucher_type_mappings, dict):
        raise HTTPException(status_code=422, detail="ledger_mappings and voucher_type_mappings must be objects")

    existing_accounts, existing_journals = await _load_existing_accounts_and_journals(
        db, ctx, current_user, client_id
    )
    planned = import_tally_xml(
        xml_content,
        client_id=client_id,
        ledger_mappings=ledger_mappings,
        voucher_type_mappings=voucher_type_mappings,
        existing_accounts=existing_accounts,
        existing_journals=existing_journals,
        strict_ledgers=strict_ledgers,
    )
    res = planned["result"]

    fatal_errors = [e for e in res.errors if e.get("code") in _FATAL_XML_ERROR_CODES]
    now = datetime.now(timezone.utc)
    if fatal_errors:
        await db.tally_jobs.insert_one(
            {
                "organization_id": ctx.organization_id,
                "client_id": client_id,
                "user_id": current_user.id,
                "direction": "import",
                "status": "FAILED",
                "ledgers_count": 0,
                "vouchers_count": 0,
                "imported_journal_ids": [],
                "imported_account_codes": [],
                "ledger_mappings": ledger_mappings,
                "warnings": res.warnings,
                "errors": res.errors,
                "reconciliation_summary": {},
                "created_at": now,
            }
        )
        raise HTTPException(
            status_code=422,
            detail=fatal_errors[0]["message"],
        )

    xml_hash = hashlib.sha256(xml_content.encode("utf-8")).hexdigest()[:24]
    job_doc = {
        "organization_id": ctx.organization_id,
        "client_id": client_id,
        "user_id": current_user.id,
        "direction": "import",
        "status": "PREVIEWED",
        "xml_hash": xml_hash,
        "xml_content": xml_content,
        "ledgers_count": len(res.ledgers),
        "vouchers_count": len(res.vouchers),
        "valid_vouchers_count": len(res.valid_vouchers),
        "duplicate_count": len(res.duplicate_vouchers),
        "unbalanced_count": len(res.unbalanced_vouchers),
        "missing_ledgers": res.missing_ledgers,
        "imported_journal_ids": [],
        "imported_account_codes": [],
        "explicit_ledger_mappings": ledger_mappings,
        "ledger_mappings": res.ledger_mappings,
        "voucher_type_mappings": res.voucher_type_mappings,
        "strict_ledgers": strict_ledgers,
        "warnings": res.warnings,
        "errors": res.errors,
        "reconciliation_summary": res.reconciliation_summary,
        "created_at": now,
    }
    ins = await db.tally_jobs.insert_one(job_doc)
    job_id = str(ins.inserted_id)

    return {
        "job_id": job_id,
        "status": "PREVIEWED",
        "client_id": client_id,
        "ledgers_found": len(res.ledgers),
        "vouchers_found": len(res.vouchers),
        "valid_vouchers_count": len(res.valid_vouchers),
        "duplicate_count": len(res.duplicate_vouchers),
        "unbalanced_count": len(res.unbalanced_vouchers),
        "missing_ledgers": res.missing_ledgers,
        "errors": res.errors,
        "warnings": res.warnings,
        "ledgers": res.ledgers,
        "vouchers": res.vouchers,
        "suggested_mappings": res.ledger_mappings,
        "coa_options": get_coa_options(),
        "trial_balance": res.trial_balance,
        "reconciliation_summary": res.reconciliation_summary,
        "format_info": TALLY_XML_FORMAT_INFO,
    }


@router.post("/confirm")
async def confirm_tally_import(
    body: dict,
    request: Request,
    ctx: TenantContext = Depends(require_permission("tally:sync")),
    _plan: dict = Depends(require_plan_feature("tally_import")),
    current_user: User = Depends(get_current_active_user),
):
    """Commit mapped Tally ledgers into `db.accounts` and valid vouchers into `db.journals`."""
    db = await get_database()
    client_id = str(body.get("client_id") or "").strip()
    job_id = (body.get("job_id") or "").strip()
    xml_content = body.get("xml_content") or ""
    strict_ledgers = bool(body.get("strict_ledgers", False))
    skip_invalid_vouchers = bool(body.get("skip_invalid_vouchers", True))

    await _resolve_client(db, ctx, current_user, client_id, request)

    job_doc = None
    if job_id:
        job_oid = parse_object_id(job_id, "tally_job")
        job_doc = await db.tally_jobs.find_one(
            {
                "_id": job_oid,
                "organization_id": ctx.organization_id,
                "client_id": client_id,
            }
        )
        if not job_doc:
            raise HTTPException(status_code=404, detail="Tally preview job not found")
        if job_doc.get("status") == "CONFIRMED":
            raise HTTPException(status_code=409, detail="Tally import job is already confirmed")
        if job_doc.get("status") == "ROLLED_BACK":
            raise HTTPException(status_code=422, detail="Cannot confirm a rolled-back job")
        if not xml_content:
            xml_content = job_doc.get("xml_content") or ""

    if not xml_content.strip():
        raise HTTPException(status_code=422, detail="xml_content or a valid preview job_id is required")

    merged_ledger_mappings = dict((job_doc or {}).get("explicit_ledger_mappings") or {})
    merged_ledger_mappings.update(body.get("ledger_mappings") or {})
    merged_vch_mappings = dict((job_doc or {}).get("voucher_type_mappings") or {})
    merged_vch_mappings.update(body.get("voucher_type_mappings") or {})

    existing_accounts, existing_journals = await _load_existing_accounts_and_journals(
        db, ctx, current_user, client_id
    )
    planned = import_tally_xml(
        xml_content,
        client_id=client_id,
        ledger_mappings=merged_ledger_mappings,
        voucher_type_mappings=merged_vch_mappings,
        existing_accounts=existing_accounts,
        existing_journals=existing_journals,
        strict_ledgers=strict_ledgers,
    )
    res = planned["result"]

    fatal_errors = [e for e in res.errors if e.get("code") in _FATAL_XML_ERROR_CODES]
    if fatal_errors:
        raise HTTPException(status_code=422, detail=fatal_errors[0]["message"])

    if strict_ledgers and res.missing_ledgers:
        raise HTTPException(
            status_code=422,
            detail=f"Missing ledger references in strict mode: {', '.join(res.missing_ledgers)}",
        )

    if not skip_invalid_vouchers and res.errors:
        raise HTTPException(
            status_code=422,
            detail=f"Tally XML validation failed with {len(res.errors)} error(s): {res.errors[0]['message']}",
        )

    if len(res.valid_vouchers) == 0 and len(res.ledgers) == 0 and len(res.duplicate_vouchers) == 0:
        raise HTTPException(status_code=422, detail="No valid ledgers or vouchers found to import")

    now = datetime.now(timezone.utc)
    if job_doc is None:
        new_job = {
            "organization_id": ctx.organization_id,
            "client_id": client_id,
            "user_id": current_user.id,
            "direction": "import",
            "status": "PREVIEWED",
            "created_at": now,
        }
        ins = await db.tally_jobs.insert_one(new_job)
        job_doc = {**new_job, "_id": ins.inserted_id}
    job_id_str = str(job_doc["_id"])

    # 1. Ensure standard COA exists & upsert mapped ledgers into db.accounts
    await _ensure_base_coa(db, current_user.id, ctx.organization_id)
    existing_codes = {
        a["code"]
        for a in await db.accounts.find({"user_id": current_user.id}).to_list(None)
        if a.get("code")
    }

    imported_account_codes: List[str] = []
    created_account_codes: List[str] = []
    for acc in planned["accounts_to_upsert"]:
        code = acc["code"]
        imported_account_codes.append(code)
        if code not in existing_codes:
            created_account_codes.append(code)
            existing_codes.add(code)
        await db.accounts.update_one(
            {"user_id": current_user.id, "code": code},
            {
                "$setOnInsert": {
                    "user_id": current_user.id,
                    "code": code,
                    "name": acc["name"],
                    "type": acc["type"],
                    "cashflow": acc.get("cashflow", "operating"),
                    "active": True,
                    "created_at": now,
                    "created_by_tally_job_id": job_id_str,
                },
                "$set": {
                    "organization_id": ctx.organization_id,
                    "tally_parent": acc.get("tally_parent", ""),
                    "updated_at": now,
                },
                "$addToSet": {
                    "tally_ledgers": {"$each": acc.get("tally_ledgers", [])},
                    "client_ids": client_id,
                },
            },
            upsert=True,
        )

    # 2. Insert valid vouchers into db.journals with accounting.py-compatible `lines`
    imported_journal_ids: List[str] = []
    for j in planned["journals_to_insert"]:
        j_doc = {
            "user_id": current_user.id,
            "organization_id": ctx.organization_id,
            "client_id": client_id,
            "voucher_type": j["voucher_type"],
            "original_voucher_type": j["original_voucher_type"],
            "voucher_number": j["voucher_number"],
            "tally_voucher_hash": j["tally_voucher_hash"],
            "date": datetime.strptime(j["date"], "%Y-%m-%d"),
            "date_iso": j["date"],
            "narration": j["narration"],
            "lines": j["lines"],
            "entries": j["entries"],
            "amount": j["amount"],
            "status": "posted",
            "source": {
                "type": "tally_xml_import",
                "job_id": job_id_str,
                "voucher_number": j["voucher_number"],
            },
            "source_system": "tally_xml_import",
            "tally_job_id": job_id_str,
            "created_at": now,
        }
        ins_j = await db.journals.insert_one(j_doc)
        imported_journal_ids.append(str(ins_j.inserted_id))

    # 3. Compute post-import reconciliation summary against client's Trial Balance
    updated_accounts, updated_journals = await _load_existing_accounts_and_journals(
        db, ctx, current_user, client_id
    )
    tb = _compute_books_trial_balance(updated_accounts, updated_journals)
    recon = reconcile_tally_vs_books(
        res.valid_vouchers,
        tb,
        journals_count=len([j for j in updated_journals if j.get("status", "posted") == "posted"]),
    )

    await db.tally_jobs.update_one(
        {"_id": job_doc["_id"]},
        {
            "$set": {
                "status": "CONFIRMED",
                "ledgers_count": len(res.ledgers),
                "vouchers_count": len(res.vouchers),
                "valid_vouchers_count": len(res.valid_vouchers),
                "duplicate_count": len(res.duplicate_vouchers),
                "unbalanced_count": len(res.unbalanced_vouchers),
                "missing_ledgers": res.missing_ledgers,
                "imported_journal_ids": imported_journal_ids,
                "imported_account_codes": imported_account_codes,
                "created_account_codes": created_account_codes,
                "ledger_mappings": res.ledger_mappings,
                "voucher_type_mappings": res.voucher_type_mappings,
                "warnings": res.warnings,
                "errors": res.errors,
                "reconciliation_summary": recon,
                "confirmed_at": now,
                "confirmed_by": str(current_user.id),
            },
            "$unset": {"xml_content": ""},
        },
    )

    await log_event(
        "TALLY_IMPORT_CONFIRMED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"tally_job:{job_id_str}",
        meta={
            "client_id": client_id,
            "imported_journals": len(imported_journal_ids),
            "upserted_accounts": len(imported_account_codes),
            "skipped_duplicates": len(res.duplicate_vouchers),
        },
        request_id=_rid(request),
    )

    return {
        "job_id": job_id_str,
        "status": "CONFIRMED",
        "client_id": client_id,
        "imported_journals_count": len(imported_journal_ids),
        "upserted_accounts_count": len(imported_account_codes),
        "skipped_duplicates": len(res.duplicate_vouchers),
        "unbalanced_skipped": len(res.unbalanced_vouchers),
        "missing_ledgers": res.missing_ledgers,
        "warnings": res.warnings,
        "errors": res.errors,
        "reconciliation_summary": recon,
        "trial_balance": tb,
    }


@router.post("/export")
async def export_tally_xml_endpoint(
    body: dict,
    request: Request,
    ctx: TenantContext = Depends(require_permission("tally:sync")),
    _plan: dict = Depends(require_plan_feature("tally_export")),
    current_user: User = Depends(get_current_active_user),
):
    """Export client `db.accounts` & `db.journals` into Tally-compliant XML and record an export job."""
    db = await get_database()
    client_id = str(body.get("client_id") or "").strip()
    reverse_ledger_mappings = body.get("reverse_ledger_mappings") or {}
    include_masters = bool(body.get("include_masters", True))

    client = await _resolve_client(db, ctx, current_user, client_id, request)
    company_name = (body.get("company_name") or client.get("name") or "TaxShield Client").strip()

    if not isinstance(reverse_ledger_mappings, dict):
        raise HTTPException(status_code=422, detail="reverse_ledger_mappings must be an object")

    accounts, journals = await _load_existing_accounts_and_journals(
        db, ctx, current_user, client_id
    )
    posted_journals = [j for j in journals if j.get("status", "posted") == "posted"]
    if not posted_journals:
        raise HTTPException(status_code=422, detail="No posted journals found for this client to export")

    xml_out = export_to_tally_xml(
        posted_journals,
        company_name=company_name,
        reverse_ledger_mappings=reverse_ledger_mappings,
        accounts=accounts if include_masters else None,
    )

    tb = _compute_books_trial_balance(accounts, posted_journals)
    now = datetime.now(timezone.utc)
    job_doc = {
        "organization_id": ctx.organization_id,
        "client_id": client_id,
        "user_id": current_user.id,
        "direction": "export",
        "status": "CONFIRMED",
        "ledgers_count": len(accounts) if include_masters else 0,
        "vouchers_count": len(posted_journals),
        "imported_journal_ids": [],
        "imported_account_codes": [],
        "ledger_mappings": reverse_ledger_mappings,
        "warnings": [],
        "errors": [],
        "reconciliation_summary": {
            "books_total_debit": tb["total_debit"],
            "books_total_credit": tb["total_credit"],
            "books_balanced": tb["balanced"],
            "exported_vouchers_count": len(posted_journals),
            "xml_bytes": len(xml_out.encode("utf-8")),
        },
        "created_at": now,
    }
    ins = await db.tally_jobs.insert_one(job_doc)
    job_id_str = str(ins.inserted_id)

    await log_event(
        "TALLY_XML_EXPORTED",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"tally_job:{job_id_str}",
        meta={"client_id": client_id, "vouchers_count": len(posted_journals)},
        request_id=_rid(request),
    )

    return {
        "job_id": job_id_str,
        "status": "CONFIRMED",
        "client_id": client_id,
        "filename": f"tally-export-{client_id}.xml",
        "xml_content": xml_out,
        "vouchers_count": len(posted_journals),
        "ledgers_count": len(accounts) if include_masters else 0,
        "trial_balance": tb,
        "format_info": TALLY_XML_FORMAT_INFO,
    }


@router.get("/jobs")
async def list_tally_jobs(
    request: Request,
    client_id: Optional[str] = None,
    ctx: TenantContext = Depends(require_permission("tally:sync")),
    current_user: User = Depends(get_current_active_user),
):
    """List Tally import/export history scoped to organization and assigned clients."""
    db = await get_database()
    q: Dict[str, Any] = {
        "$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}]
    }
    if client_id:
        await _resolve_client(db, ctx, current_user, client_id, request)
        q["client_id"] = str(client_id).strip()
    elif not ctx.is_firm_wide():
        q["client_id"] = {"$in": ctx.assigned_client_ids}

    rows = await db.tally_jobs.find(q, {"xml_content": 0}).sort("created_at", -1).to_list(100)
    return {
        "jobs": [_serialize(r) for r in rows],
        "format_info": TALLY_XML_FORMAT_INFO,
    }


@router.post("/jobs/{job_id}/rollback")
async def rollback_tally_job(
    job_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_permission("tally:sync")),
    current_user: User = Depends(get_current_active_user),
):
    """Failure recovery: remove journals/accounts created by a CONFIRMED import job and mark ROLLED_BACK."""
    db = await get_database()
    job_oid = parse_object_id(job_id, "tally_job")
    job = await db.tally_jobs.find_one(
        {
            "_id": job_oid,
            "$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}],
        }
    )
    if not job:
        raise HTTPException(status_code=404, detail="Tally job not found")

    client_id = str(job.get("client_id") or "")
    if client_id:
        await check_client_access(db, ctx, client_id, request=request, email=current_user.email)

    if job.get("direction") != "import":
        raise HTTPException(status_code=422, detail="Only import jobs can be rolled back")
    if job.get("status") == "ROLLED_BACK":
        raise HTTPException(status_code=409, detail="Tally import job is already rolled back")
    if job.get("status") != "CONFIRMED":
        raise HTTPException(status_code=422, detail="Only CONFIRMED import jobs can be rolled back")

    journal_oids = [
        ObjectId(jid) for jid in (job.get("imported_journal_ids") or []) if ObjectId.is_valid(str(jid))
    ]
    removed_journals = 0
    if journal_oids:
        del_res = await db.journals.delete_many(
            {
                "_id": {"$in": journal_oids},
                "$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}],
            }
        )
        removed_journals = int(del_res.deleted_count)

    # Clean up any custom accounts solely created by this job if no remaining posted journal references them
    removed_accounts = 0
    created_codes = job.get("created_account_codes") or []
    if created_codes:
        remaining_journals = await db.journals.find(
            {"$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}]}
        ).to_list(None)
        used_codes = {
            ln.get("account_code")
            for j in remaining_journals
            for ln in (j.get("lines") or [])
            if ln.get("account_code")
        }
        deletable_codes = [c for c in created_codes if c not in used_codes]
        if deletable_codes:
            del_acc = await db.accounts.delete_many(
                {
                    "user_id": current_user.id,
                    "code": {"$in": deletable_codes},
                    "created_by_tally_job_id": job_id,
                }
            )
            removed_accounts = int(del_acc.deleted_count)

    now = datetime.now(timezone.utc)
    await db.tally_jobs.update_one(
        {"_id": job["_id"]},
        {
            "$set": {
                "status": "ROLLED_BACK",
                "rolled_back_at": now,
                "rolled_back_by": str(current_user.id),
                "rollback_summary": {
                    "removed_journals_count": removed_journals,
                    "removed_accounts_count": removed_accounts,
                },
            }
        },
    )

    await log_event(
        "TALLY_IMPORT_ROLLED_BACK",
        user_id=current_user.id,
        organization_id=ctx.organization_id,
        obj=f"tally_job:{job_id}",
        meta={
            "client_id": client_id,
            "removed_journals_count": removed_journals,
            "removed_accounts_count": removed_accounts,
        },
        request_id=_rid(request),
    )

    return {
        "job_id": job_id,
        "status": "ROLLED_BACK",
        "client_id": client_id,
        "removed_journals_count": removed_journals,
        "removed_accounts_count": removed_accounts,
    }


@router.get("/reconcile")
async def reconcile_tally(
    client_id: str,
    request: Request,
    job_id: Optional[str] = None,
    ctx: TenantContext = Depends(require_permission("tally:sync")),
    current_user: User = Depends(get_current_active_user),
):
    """Compare Tally XML import/export totals against TaxShield client Trial Balance totals."""
    db = await get_database()
    client = await _resolve_client(db, ctx, current_user, client_id, request)

    accounts, journals = await _load_existing_accounts_and_journals(
        db, ctx, current_user, client_id
    )
    posted_journals = [j for j in journals if j.get("status", "posted") == "posted"]
    tb = _compute_books_trial_balance(accounts, posted_journals)

    job_query: Dict[str, Any] = {
        "client_id": client_id,
        "direction": "import",
        "status": "CONFIRMED",
        "$or": [{"organization_id": ctx.organization_id}, {"user_id": current_user.id}],
    }
    if job_id:
        job_query["_id"] = parse_object_id(job_id, "tally_job")

    confirmed_imports = await db.tally_jobs.find(job_query, {"xml_content": 0}).sort("confirmed_at", -1).to_list(None)
    latest_import = confirmed_imports[0] if confirmed_imports else None

    # Sum totals across all confirmed (non-rolled-back) Tally import jobs for this client
    tally_imported_journals = [
        j for j in posted_journals if j.get("source_system") == "tally_xml_import"
    ]
    tally_vouchers_as_summary = [
        {
            "total_debit": float(j.get("amount") or sum(ln.get("debit", 0) for ln in (j.get("lines") or []))),
            "total_credit": float(j.get("amount") or sum(ln.get("credit", 0) for ln in (j.get("lines") or []))),
        }
        for j in tally_imported_journals
    ]

    reconciliation = reconcile_tally_vs_books(
        tally_vouchers_as_summary,
        tb,
        journals_count=len(posted_journals),
    )

    return {
        "client_id": client_id,
        "client_name": client.get("name", ""),
        "confirmed_import_jobs_count": len(confirmed_imports),
        "latest_import_job": _serialize(latest_import) if latest_import else None,
        "reconciliation": reconciliation,
        "trial_balance": tb,
        "format_info": TALLY_XML_FORMAT_INFO,
    }
