"""TaxShield Professional — Configurable Compliance Automation & Versioned Rules Registry.

Implements:
- Deterministic, versioned, reviewable `compliance_rules` registry (with provenance,
  effective dates, validation lifecycle, and SHA-256 checksums)
- Seeded Indian statutory rules for FY 2024-25 and FY 2025-26 across:
  GST, TDS, ITR, ADVANCE_TAX, ROC, TAX_AUDIT
- Idempotent recurring compliance task generator matched to client registrations
  (`gstin`, `tan`, `cin_llpin`, `tax_audit_applicable`), `entity_type`, `services`,
  `financial_year`, and `tax_period`.
"""
from __future__ import annotations

import calendar
import hashlib
import json
from datetime import date, datetime, timezone
from typing import Any, Optional

from bson import ObjectId

from app.tax_periods import parse_fy

COMPLIANCE_DOMAINS: tuple[str, ...] = (
    "GST",
    "TDS",
    "ITR",
    "ADVANCE_TAX",
    "ROC",
    "TAX_AUDIT",
)

RULE_VALIDATION_STATUSES: tuple[str, ...] = (
    "DRAFT",
    "TESTED",
    "APPROVED",
    "ACTIVE",
)

FREQUENCIES: tuple[str, ...] = (
    "monthly",
    "quarterly",
    "annual",
    "event",
)

REGISTRATION_TYPES: tuple[str, ...] = (
    "gstin",
    "tan",
    "cin_llpin",
    "tax_audit_applicable",
    "none",
)

_QUARTER_END_MONTHS: dict[int, str] = {
    6: "Q1",
    9: "Q2",
    12: "Q3",
    3: "Q4",
}

_QUARTER_TO_MONTH: dict[str, int] = {
    "Q1": 6,
    "Q2": 9,
    "Q3": 12,
    "Q4": 3,
}

_SERVICE_DOMAIN_HINTS: dict[str, set[str]] = {
    "GST": {"GST", "GST-01", "GST-02", "GST-03"},
    "TDS": {"TDS", "TDS-01", "TDS-02"},
    "ITR": {"ITR", "ITR-01", "ITR-02", "ITR-03"},
    "ADVANCE_TAX": {"ADVANCE_TAX", "ITR-04", "ITR"},
    "ROC": {"ROC", "MCA", "MCA-01"},
    "TAX_AUDIT": {"TAX_AUDIT", "AUD-01", "AUDIT"},
}


def compute_rule_checksum(rule: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 checksum over canonical statutory rule fields."""
    canonical = {
        "rule_code": rule.get("rule_code", ""),
        "domain": rule.get("domain", ""),
        "title": rule.get("title", ""),
        "frequency": rule.get("frequency", ""),
        "entity_types": sorted(rule.get("entity_types") or []),
        "registration_required": rule.get("registration_required", "none"),
        "due_day": rule.get("due_day"),
        "due_month_offset": rule.get("due_month_offset"),
        "fixed_month": rule.get("fixed_month"),
        "fixed_day": rule.get("fixed_day"),
        "fy_year_offset": rule.get("fy_year_offset", 0),
        "quarter_code": rule.get("quarter_code"),
        "installment_pct": rule.get("installment_pct"),
        "effective_from": rule.get("effective_from", ""),
        "effective_until": rule.get("effective_until", ""),
        "version": int(rule.get("version", 1)),
        "source_authority": rule.get("source_authority", ""),
        "source_citation": rule.get("source_citation", ""),
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_seed_rules() -> list[dict[str, Any]]:
    """Deterministic Indian statutory rule definitions covering FY 2024-25 & FY 2025-26."""
    eff_from = "2024-04-01"
    eff_until = "2026-03-31"
    specs = [
        # ---------------- GST ----------------
        {
            "rule_code": "GST_GSTR1_MONTHLY",
            "domain": "GST",
            "title": "GSTR-1 Outward Supplies Return",
            "description": "Monthly statement of outward supplies for regular GST taxpayers (11th of following month).",
            "frequency": "monthly",
            "entity_types": ["all"],
            "registration_required": "gstin",
            "due_day": 11,
            "due_month_offset": 1,
            "fixed_month": None,
            "fixed_day": None,
            "fy_year_offset": 0,
            "priority": "high",
            "source_authority": "CBIC (CGST Act Sec 37 / Rule 59)",
            "source_citation": "Notification No. 83/2020-Central Tax (11th of succeeding month)",
            "required_documents": [
                "Sales Register / Tax Invoices",
                "Credit & Debit Notes Register",
                "HSN Summary & B2C Breakup",
                "E-Invoice / IRN Reconciliation",
            ],
        },
        {
            "rule_code": "GST_GSTR3B_MONTHLY",
            "domain": "GST",
            "title": "GSTR-3B Summary Return & Tax Settlement",
            "description": "Monthly summary return, 8-way GSTR-2B ITC reconciliation, and net cash/credit tax payment (20th).",
            "frequency": "monthly",
            "entity_types": ["all"],
            "registration_required": "gstin",
            "due_day": 20,
            "due_month_offset": 1,
            "fixed_month": None,
            "fixed_day": None,
            "fy_year_offset": 0,
            "priority": "critical",
            "source_authority": "CBIC (CGST Act Sec 39 / Rule 61)",
            "source_citation": "CGST Rule 61(1) (20th of succeeding month)",
            "required_documents": [
                "GSTR-2B Auto-Drafted ITC Statement",
                "Purchase Register & Sec 17(5) Blocked Credit Review",
                "Electronic Cash / Credit Ledger Challan PMT-06",
            ],
        },
        {
            "rule_code": "GST_GSTR9_ANNUAL",
            "domain": "GST",
            "title": "GSTR-9 / 9C Annual GST Return & Reconciliation",
            "description": "Annual GST return (GSTR-9) and self-certified reconciliation statement (GSTR-9C) due 31 Dec.",
            "frequency": "annual",
            "entity_types": ["all"],
            "registration_required": "gstin",
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 12,
            "fixed_day": 31,
            "fy_year_offset": 1,
            "priority": "high",
            "source_authority": "CBIC (CGST Act Sec 44 / Rule 80)",
            "source_citation": "CGST Rule 80(1) & 80(3) (31st December following FY)",
            "required_documents": [
                "Audited Financial Statements",
                "Annual GSTR-1 vs GSTR-3B vs Books Reconciliation",
                "ITC Reversal & Rule 42/43 Working",
            ],
        },
        # ---------------- TDS ----------------
        {
            "rule_code": "TDS_CHALLAN_MONTHLY",
            "domain": "TDS",
            "title": "Monthly TDS / TCS Challan Deposit (ITNS 281)",
            "description": "Monthly deposit of tax deducted at source under Chapter XVII-B (7th of following month).",
            "frequency": "monthly",
            "entity_types": ["all"],
            "registration_required": "tan",
            "due_day": 7,
            "due_month_offset": 1,
            "fixed_month": None,
            "fixed_day": None,
            "fy_year_offset": 0,
            "priority": "high",
            "source_authority": "CBDT (Income-tax Act Sec 200 / Rule 30)",
            "source_citation": "Income-tax Rules, Rule 30(2) (7th day from end of month of deduction)",
            "required_documents": [
                "Section-wise TDS Deduction Summary",
                "ITNS 281 Challan Receipt & BSR Code",
            ],
        },
        {
            "rule_code": "TDS_RETURN_Q1",
            "domain": "TDS",
            "title": "Quarterly TDS Return Q1 (24Q / 26Q / 27Q)",
            "description": "Q1 (Apr-Jun) quarterly TDS statement filing due July 31.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "tan",
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 7,
            "fixed_day": 31,
            "fy_year_offset": 0,
            "quarter_code": "Q1",
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 200(3) / Rule 31A)",
            "source_citation": "Income-tax Rules, Rule 31A(2) Table — Q1 (31st July)",
            "required_documents": [
                "OLTAS Challan Verification & CSI File",
                "Deductee PAN Verification Report",
                "FVU Validated Return (.fvu) & Form 27A",
            ],
        },
        {
            "rule_code": "TDS_RETURN_Q2",
            "domain": "TDS",
            "title": "Quarterly TDS Return Q2 (24Q / 26Q / 27Q)",
            "description": "Q2 (Jul-Sep) quarterly TDS statement filing due October 31.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "tan",
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 10,
            "fixed_day": 31,
            "fy_year_offset": 0,
            "quarter_code": "Q2",
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 200(3) / Rule 31A)",
            "source_citation": "Income-tax Rules, Rule 31A(2) Table — Q2 (31st October)",
            "required_documents": [
                "OLTAS Challan Verification & CSI File",
                "Deductee PAN Verification Report",
                "FVU Validated Return (.fvu) & Form 27A",
            ],
        },
        {
            "rule_code": "TDS_RETURN_Q3",
            "domain": "TDS",
            "title": "Quarterly TDS Return Q3 (24Q / 26Q / 27Q)",
            "description": "Q3 (Oct-Dec) quarterly TDS statement filing due January 31.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "tan",
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 1,
            "fixed_day": 31,
            "fy_year_offset": 1,
            "quarter_code": "Q3",
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 200(3) / Rule 31A)",
            "source_citation": "Income-tax Rules, Rule 31A(2) Table — Q3 (31st January)",
            "required_documents": [
                "OLTAS Challan Verification & CSI File",
                "Deductee PAN Verification Report",
                "FVU Validated Return (.fvu) & Form 27A",
            ],
        },
        {
            "rule_code": "TDS_RETURN_Q4",
            "domain": "TDS",
            "title": "Quarterly TDS Return Q4 (24Q / 26Q / 27Q)",
            "description": "Q4 (Jan-Mar) quarterly TDS statement filing due May 31.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "tan",
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 5,
            "fixed_day": 31,
            "fy_year_offset": 1,
            "quarter_code": "Q4",
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 200(3) / Rule 31A)",
            "source_citation": "Income-tax Rules, Rule 31A(2) Table — Q4 (31st May)",
            "required_documents": [
                "OLTAS Challan Verification & CSI File",
                "Deductee PAN Verification Report",
                "FVU Validated Return (.fvu) & Form 27A",
            ],
        },
        # ---------------- ITR ----------------
        {
            "rule_code": "ITR_NON_AUDIT",
            "domain": "ITR",
            "title": "Income Tax Return — Individual / Non-Audit",
            "description": "Annual Income Tax Return for individuals, HUFs, and non-audit assessees due July 31.",
            "frequency": "annual",
            "entity_types": ["individual", "proprietorship", "huf", "partnership", "aop_boi", "trust"],
            "registration_required": "none",
            "requires_non_audit": True,
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 7,
            "fixed_day": 31,
            "fy_year_offset": 1,
            "priority": "high",
            "source_authority": "CBDT (Income-tax Act Sec 139(1) Explanation 2(c))",
            "source_citation": "Sec 139(1) — Non-audit assessees (31st July of AY)",
            "required_documents": [
                "Form 16 / Salary Certificate",
                "AIS / TIS & Form 26AS Reconciliation",
                "Bank Statements & Interest Certificates",
                "Chapter VI-A Investment Proofs",
            ],
        },
        {
            "rule_code": "ITR_AUDIT",
            "domain": "ITR",
            "title": "Income Tax Return — Audit Cases (ITR-3 / ITR-5 / ITR-6)",
            "description": "Annual Income Tax Return for companies and tax-audit assessees due October 31.",
            "frequency": "annual",
            "entity_types": ["pvt_ltd", "pub_ltd", "llp", "partnership", "proprietorship", "individual", "huf", "trust"],
            "registration_required": "none",
            "requires_audit_or_corporate": True,
            "due_day": 31,
            "due_month_offset": None,
            "fixed_month": 10,
            "fixed_day": 31,
            "fy_year_offset": 1,
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 139(1) Explanation 2(a))",
            "source_citation": "Sec 139(1) — Corporate & Tax Audit assessees (31st October of AY)",
            "required_documents": [
                "Signed Audited Financial Statements",
                "Form 3CA/3CB-3CD UDIN Reference",
                "AIS / Form 26AS & MAT/AMT Computation",
                "Tax Computation & Challan 280 Verification",
            ],
        },
        {
            "rule_code": "ITR_TRANSFER_PRICING",
            "domain": "ITR",
            "title": "Income Tax Return — Transfer Pricing (Sec 92E)",
            "description": "Annual Income Tax Return for assessees required to furnish Form 3CEB due November 30.",
            "frequency": "annual",
            "entity_types": ["pvt_ltd", "pub_ltd", "llp", "partnership"],
            "registration_required": "none",
            "requires_transfer_pricing": True,
            "due_day": 30,
            "due_month_offset": None,
            "fixed_month": 11,
            "fixed_day": 30,
            "fy_year_offset": 1,
            "priority": "high",
            "source_authority": "CBDT (Income-tax Act Sec 139(1) Explanation 2(aa))",
            "source_citation": "Sec 139(1) — Assessees covered u/s 92E (30th November of AY)",
            "required_documents": [
                "Form 3CEB Accountant Report",
                "Transfer Pricing Study & Benchmarking",
                "Audited Financial Statements",
            ],
        },
        # ---------------- ADVANCE TAX ----------------
        {
            "rule_code": "ADV_TAX_Q1",
            "domain": "ADVANCE_TAX",
            "title": "Advance Tax Installment 1 (15% Cumulative)",
            "description": "First statutory advance tax installment (not less than 15% of estimated tax) due June 15.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "none",
            "due_day": 15,
            "due_month_offset": None,
            "fixed_month": 6,
            "fixed_day": 15,
            "fy_year_offset": 0,
            "quarter_code": "Q1",
            "installment_pct": 15,
            "priority": "high",
            "source_authority": "CBDT (Income-tax Act Sec 211(1)(a))",
            "source_citation": "Sec 211 — On or before 15th June (15%)",
            "required_documents": [
                "Estimated Income & Tax Worksheet",
                "Challan 280 Payment Receipt",
            ],
        },
        {
            "rule_code": "ADV_TAX_Q2",
            "domain": "ADVANCE_TAX",
            "title": "Advance Tax Installment 2 (45% Cumulative)",
            "description": "Second statutory advance tax installment (45% cumulative) due September 15.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "none",
            "due_day": 15,
            "due_month_offset": None,
            "fixed_month": 9,
            "fixed_day": 15,
            "fy_year_offset": 0,
            "quarter_code": "Q2",
            "installment_pct": 45,
            "priority": "high",
            "source_authority": "CBDT (Income-tax Act Sec 211(1)(a))",
            "source_citation": "Sec 211 — On or before 15th September (45%)",
            "required_documents": [
                "Revised YTD Profit & Tax Estimate",
                "Challan 280 Payment Receipt",
            ],
        },
        {
            "rule_code": "ADV_TAX_Q3",
            "domain": "ADVANCE_TAX",
            "title": "Advance Tax Installment 3 (75% Cumulative)",
            "description": "Third statutory advance tax installment (75% cumulative) due December 15.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "none",
            "due_day": 15,
            "due_month_offset": None,
            "fixed_month": 12,
            "fixed_day": 15,
            "fy_year_offset": 0,
            "quarter_code": "Q3",
            "installment_pct": 75,
            "priority": "high",
            "source_authority": "CBDT (Income-tax Act Sec 211(1)(a))",
            "source_citation": "Sec 211 — On or before 15th December (75%)",
            "required_documents": [
                "Q3 Income Projection & TDS Credit Check",
                "Challan 280 Payment Receipt",
            ],
        },
        {
            "rule_code": "ADV_TAX_Q4",
            "domain": "ADVANCE_TAX",
            "title": "Advance Tax Installment 4 (100% Cumulative)",
            "description": "Final statutory advance tax installment (100% of tax liability) due March 15.",
            "frequency": "quarterly",
            "entity_types": ["all"],
            "registration_required": "none",
            "due_day": 15,
            "due_month_offset": None,
            "fixed_month": 3,
            "fixed_day": 15,
            "fy_year_offset": 1,
            "quarter_code": "Q4",
            "installment_pct": 100,
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 211(1)(a))",
            "source_citation": "Sec 211 — On or before 15th March (100%)",
            "required_documents": [
                "Full-Year Tax Estimate & Capital Gains Review",
                "Challan 280 Payment Receipt",
            ],
        },
        # ---------------- ROC / MCA ----------------
        {
            "rule_code": "ROC_AOC4",
            "domain": "ROC",
            "title": "MCA Form AOC-4 Financial Statements Filing",
            "description": "Filing of Balance Sheet, P&L, Board Report & Auditor Report within 30 days of AGM (Oct 29).",
            "frequency": "annual",
            "entity_types": ["pvt_ltd", "pub_ltd"],
            "registration_required": "cin_llpin",
            "due_day": 29,
            "due_month_offset": None,
            "fixed_month": 10,
            "fixed_day": 29,
            "fy_year_offset": 1,
            "priority": "high",
            "source_authority": "MCA (Companies Act 2013 Sec 137)",
            "source_citation": "Sec 137(1) — Within 30 days of AGM (baseline Sep 30 AGM -> Oct 29)",
            "required_documents": [
                "Signed Audited Financial Statements",
                "Independent Auditor Report & Board Report",
                "AGM Notice & Minutes",
            ],
        },
        {
            "rule_code": "ROC_MGT7",
            "domain": "ROC",
            "title": "MCA Form MGT-7 / MGT-7A Annual Return",
            "description": "Annual Return filing within 60 days of AGM (Nov 28).",
            "frequency": "annual",
            "entity_types": ["pvt_ltd", "pub_ltd"],
            "registration_required": "cin_llpin",
            "due_day": 28,
            "due_month_offset": None,
            "fixed_month": 11,
            "fixed_day": 28,
            "fy_year_offset": 1,
            "priority": "high",
            "source_authority": "MCA (Companies Act 2013 Sec 92)",
            "source_citation": "Sec 92(4) — Within 60 days of AGM (baseline Sep 30 AGM -> Nov 28)",
            "required_documents": [
                "Shareholding Pattern & Member Register",
                "Director & KMP Details",
                "Board & General Meeting Dates Summary",
            ],
        },
        {
            "rule_code": "ROC_DIR3_KYC",
            "domain": "ROC",
            "title": "MCA Form DIR-3 KYC / DIR-3 KYC-WEB",
            "description": "Annual KYC verification for all active DIN holders due September 30.",
            "frequency": "annual",
            "entity_types": ["pvt_ltd", "pub_ltd", "llp"],
            "registration_required": "cin_llpin",
            "due_day": 30,
            "due_month_offset": None,
            "fixed_month": 9,
            "fixed_day": 30,
            "fy_year_offset": 1,
            "priority": "high",
            "source_authority": "MCA (Companies (Appointment and Qualification of Directors) Rules, Rule 12A)",
            "source_citation": "Rule 12A — On or before 30th September each year",
            "required_documents": [
                "Director PAN, Aadhaar & Passport (if applicable)",
                "Personal Mobile & Email OTP Verification",
                "Active DSC of Director & Certifying CA/CS",
            ],
        },
        # ---------------- TAX AUDIT ----------------
        {
            "rule_code": "TAX_AUDIT_3CD",
            "domain": "TAX_AUDIT",
            "title": "Tax Audit Report Form 3CA/3CB-3CD (Sec 44AB)",
            "description": "Statutory Tax Audit Report & Statement of Particulars u/s 44AB with UDIN due September 30.",
            "frequency": "annual",
            "entity_types": ["all"],
            "registration_required": "tax_audit_applicable",
            "due_day": 30,
            "due_month_offset": None,
            "fixed_month": 9,
            "fixed_day": 30,
            "fy_year_offset": 1,
            "priority": "critical",
            "source_authority": "CBDT (Income-tax Act Sec 44AB / Rule 6G)",
            "source_citation": "Sec 44AB Explanation(ii) — Specified date 30th September of AY",
            "required_documents": [
                "Audited Balance Sheet & Profit and Loss A/c",
                "Form 3CD Clauses 1–44 Working Papers",
                "MSME Sec 43B(h) Ageing Schedule",
                "ICAI UDIN Generation & Client Portal Acceptance",
            ],
        },
    ]

    seeded: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc)
    for spec in specs:
        doc = {
            **spec,
            "effective_from": eff_from,
            "effective_until": eff_until,
            "version": 1,
            "validation_status": "ACTIVE",
            "created_by": "system_seed",
            "approved_by": "system_seed",
            "approved_at": now,
            "created_at": now,
            "updated_at": now,
        }
        doc["checksum"] = compute_rule_checksum(doc)
        seeded.append(doc)
    return seeded


DEFAULT_COMPLIANCE_RULES: list[dict[str, Any]] = _build_seed_rules()


async def seed_compliance_rules(db) -> int:
    """Deterministically seed `db.compliance_rules` if empty. Returns inserted count."""
    count = await db.compliance_rules.count_documents({})
    if count > 0:
        return 0
    inserted = 0
    for rule in _build_seed_rules():
        res = await db.compliance_rules.update_one(
            {"rule_code": rule["rule_code"], "version": rule["version"]},
            {"$setOnInsert": rule},
            upsert=True,
        )
        if res.upserted_id is not None:
            inserted += 1
    return inserted


def validate_rule_payload(data: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a compliance rule payload."""
    rule_code = (data.get("rule_code") or "").strip().upper()
    if not rule_code:
        raise ValueError("rule_code is required")

    domain = (data.get("domain") or "").strip().upper()
    if domain not in COMPLIANCE_DOMAINS:
        raise ValueError(f"domain must be one of {COMPLIANCE_DOMAINS}")

    title = (data.get("title") or "").strip()
    if not title:
        raise ValueError("title is required")

    frequency = (data.get("frequency") or "monthly").strip().lower()
    if frequency not in FREQUENCIES:
        raise ValueError(f"frequency must be one of {FREQUENCIES}")

    reg_req = (data.get("registration_required") or "none").strip()
    if reg_req not in REGISTRATION_TYPES:
        raise ValueError(f"registration_required must be one of {REGISTRATION_TYPES}")

    eff_from = (data.get("effective_from") or "").strip()
    eff_until = (data.get("effective_until") or "").strip()
    if not eff_from:
        raise ValueError("effective_from (YYYY-MM-DD) is required")
    try:
        d_from = date.fromisoformat(eff_from)
        if eff_until:
            d_until = date.fromisoformat(eff_until)
            if d_until < d_from:
                raise ValueError("effective_until must be on or after effective_from")
    except ValueError as e:
        raise ValueError(f"Invalid effective date range: {e}")

    source_authority = (data.get("source_authority") or "").strip()
    source_citation = (data.get("source_citation") or "").strip()
    if not source_authority or not source_citation:
        raise ValueError("source_authority and source_citation are required for rule provenance")

    due_day = data.get("due_day")
    fixed_month = data.get("fixed_month")
    fixed_day = data.get("fixed_day")
    due_month_offset = data.get("due_month_offset")

    if frequency == "monthly" and due_day is None:
        raise ValueError("due_day is required for monthly rules")
    if frequency in ("quarterly", "annual") and (fixed_month is None or fixed_day is None):
        raise ValueError("fixed_month and fixed_day are required for quarterly/annual rules")

    if due_day is not None and not (1 <= int(due_day) <= 31):
        raise ValueError("due_day must be between 1 and 31")
    if fixed_month is not None and not (1 <= int(fixed_month) <= 12):
        raise ValueError("fixed_month must be between 1 and 12")
    if fixed_day is not None and not (1 <= int(fixed_day) <= 31):
        raise ValueError("fixed_day must be between 1 and 31")

    raw_status = (data.get("validation_status") or "DRAFT").strip().upper()
    if raw_status not in ("DRAFT", "TESTED"):
        # New rules must enter as DRAFT or TESTED and go through /approve before ACTIVE
        raw_status = "DRAFT"

    return {
        "rule_code": rule_code,
        "domain": domain,
        "title": title,
        "description": (data.get("description") or "").strip(),
        "frequency": frequency,
        "entity_types": list(data.get("entity_types") or ["all"]),
        "registration_required": reg_req,
        "requires_non_audit": bool(data.get("requires_non_audit", False)),
        "requires_audit_or_corporate": bool(data.get("requires_audit_or_corporate", False)),
        "requires_transfer_pricing": bool(data.get("requires_transfer_pricing", False)),
        "due_day": int(due_day) if due_day is not None else None,
        "due_month_offset": int(due_month_offset) if due_month_offset is not None else (1 if frequency == "monthly" else None),
        "fixed_month": int(fixed_month) if fixed_month is not None else None,
        "fixed_day": int(fixed_day) if fixed_day is not None else None,
        "fy_year_offset": int(data.get("fy_year_offset", 0)),
        "quarter_code": (data.get("quarter_code") or "").strip().upper() or None,
        "installment_pct": int(data["installment_pct"]) if data.get("installment_pct") is not None else None,
        "effective_from": eff_from,
        "effective_until": eff_until,
        "source_authority": source_authority,
        "source_citation": source_citation,
        "priority": (data.get("priority") or "high").strip().lower(),
        "required_documents": [str(x).strip() for x in (data.get("required_documents") or []) if str(x).strip()],
        "validation_status": raw_status,
    }


def _safe_date(year: int, month: int, day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def _fy_months(fy_start: int) -> list[tuple[int, int]]:
    """Return ordered 12 (year, month) pairs for Indian FY (Apr..Mar)."""
    return [(fy_start, m) for m in range(4, 13)] + [(fy_start + 1, m) for m in range(1, 4)]


def _parse_tax_period(financial_year: str, tax_period: Optional[str]) -> dict[str, Any]:
    """Resolve requested tax_period into target monthly periods, quarters, and annual flag."""
    fy_start = parse_fy(financial_year)
    tp = (tax_period or "").strip().upper()

    if not tp or tp == "ANNUAL":
        return {
            "mode": "annual",
            "months": [],
            "quarters": ["Q1", "Q2", "Q3", "Q4"],
            "include_annual": True,
        }

    if tp in ("ALL", "FULL_FY"):
        return {
            "mode": "full_fy",
            "months": _fy_months(fy_start),
            "quarters": ["Q1", "Q2", "Q3", "Q4"],
            "include_annual": True,
        }

    if tp in ("Q1", "Q2", "Q3", "Q4"):
        return {
            "mode": "quarter",
            "months": [],
            "quarters": [tp],
            "include_annual": False,
        }

    # YYYY-MM format
    if len(tp) == 7 and tp[4] == "-":
        try:
            yr = int(tp[:4])
            mo = int(tp[5:7])
        except ValueError:
            raise ValueError(f"Invalid tax_period: {tax_period!r}")
        if not (1 <= mo <= 12):
            raise ValueError(f"Invalid month in tax_period: {tax_period!r}")
        expected_fy_start = yr if mo >= 4 else yr - 1
        if expected_fy_start != fy_start:
            raise ValueError(
                f"tax_period {tax_period!r} does not fall within financial_year {financial_year!r}"
            )
        quarters = [_QUARTER_END_MONTHS[mo]] if mo in _QUARTER_END_MONTHS else []
        return {
            "mode": "month",
            "months": [(yr, mo)],
            "quarters": quarters,
            "include_annual": False,
        }

    raise ValueError(
        f"Unsupported tax_period {tax_period!r}. Use 'YYYY-MM', 'Q1'-'Q4', 'ANNUAL', or 'FULL_FY'."
    )


def _rule_is_effective(rule: dict[str, Any], ref_date: str) -> bool:
    eff_from = (rule.get("effective_from") or "").strip()
    eff_until = (rule.get("effective_until") or "").strip()
    if eff_from and ref_date < eff_from:
        return False
    if eff_until and ref_date > eff_until:
        return False
    return True


def _client_matches_rule(client: dict[str, Any], rule: dict[str, Any]) -> bool:
    """Evaluate client registrations, entity_type, and services against a rule."""
    if str(client.get("status", "active")).lower() in ("inactive", "archived", "deleted"):
        return False

    entity_type = (client.get("entity_type") or "proprietorship").strip().lower()
    gstin = (client.get("gstin") or "").strip()
    tan = (client.get("tan") or "").strip()
    cin_llpin = (client.get("cin_llpin") or "").strip().upper()
    tds_applicable = bool(client.get("tds_applicable", bool(tan)))
    tax_audit_applicable = bool(client.get("tax_audit_applicable", False))
    gst_freq = (client.get("gst_frequency") or ("monthly" if gstin else "none")).strip().lower()

    # 1. Registration gates
    reg_req = rule.get("registration_required", "none")
    if reg_req == "gstin":
        if not gstin or gst_freq == "none":
            return False
    elif reg_req == "tan":
        if not (tan or tds_applicable):
            return False
    elif reg_req == "cin_llpin":
        if not cin_llpin:
            return False
    elif reg_req == "tax_audit_applicable":
        if not tax_audit_applicable:
            return False

    # 2. Domain-specific flags
    domain = rule.get("domain", "")
    if domain == "ADVANCE_TAX" and client.get("advance_tax_applicable") is False:
        return False

    is_corporate = entity_type in ("pvt_ltd", "pub_ltd", "llp") or (
        len(cin_llpin) == 21 and cin_llpin[:1] in ("L", "U")
    )
    if rule.get("requires_non_audit") and (tax_audit_applicable or is_corporate):
        return False
    if rule.get("requires_audit_or_corporate") and not (tax_audit_applicable or is_corporate):
        return False
    if rule.get("requires_transfer_pricing") and not bool(client.get("transfer_pricing_applicable", False)):
        return False

    # 3. Entity type check
    allowed_entities = [str(e).lower() for e in (rule.get("entity_types") or ["all"])]
    if "all" not in allowed_entities:
        # Allow CIN-registered corporate entities even if client.entity_type defaulted
        if reg_req == "cin_llpin" and len(cin_llpin) == 21 and cin_llpin[:1] in ("L", "U"):
            pass
        elif entity_type not in allowed_entities:
            return False

    # 4. Optional explicit client `services` filter
    client_services = client.get("services")
    if isinstance(client_services, list) and len(client_services) > 0:
        norm_services = {str(s).strip().upper() for s in client_services if str(s).strip()}
        hints = _SERVICE_DOMAIN_HINTS.get(domain, {domain})
        if not (norm_services & hints) and rule.get("rule_code", "").upper() not in norm_services:
            return False

    return True


def _select_active_rules_for_date(rules: list[dict[str, Any]], ref_date: str) -> list[dict[str, Any]]:
    """Filter ACTIVE rules effective on `ref_date` and keep highest version per `rule_code`."""
    by_code: dict[str, dict[str, Any]] = {}
    for r in rules:
        if r.get("validation_status") != "ACTIVE":
            continue
        if not _rule_is_effective(r, ref_date):
            continue
        code = r["rule_code"]
        prev = by_code.get(code)
        if prev is None or int(r.get("version", 1)) > int(prev.get("version", 1)):
            by_code[code] = r
    return list(by_code.values())


def _quarter_ref_date(fy_start: int, quarter_code: str) -> str:
    m = _QUARTER_TO_MONTH[quarter_code]
    yr = fy_start if m >= 4 else fy_start + 1
    return _safe_date(yr, m, 31).isoformat()


def _build_task_document(
    *,
    org_id: Any,
    actor_id: Any,
    client: dict[str, Any],
    rule: dict[str, Any],
    financial_year: str,
    period: str,
    due_date: str,
) -> dict[str, Any]:
    cid = str(client.get("_id") or client.get("id") or "")
    cname = client.get("name", "")
    now = datetime.now(timezone.utc)
    req_docs = [
        {
            "name": doc_name,
            "attached": False,
            "document_id": None,
            "uploaded_at": None,
        }
        for doc_name in (rule.get("required_documents") or [])
    ]
    checklist = [{"item": doc_name, "done": False} for doc_name in (rule.get("required_documents") or [])]
    compliance_key = f"{str(org_id)}:{cid}:{rule['rule_code']}:{financial_year}:{period}"

    return {
        "organization_id": org_id,
        "user_id": actor_id,
        "task_code": f"TSK-{str(ObjectId())[:6].upper()}",
        "title": f"{rule['title']} — {period} (FY {financial_year})",
        "description": rule.get("description", ""),
        "client_id": cid,
        "client_name": cname,
        "rule_code": rule["rule_code"],
        "rule_version": int(rule.get("version", 1)),
        "rule_id": str(rule.get("_id") or ""),
        "compliance_type": rule["domain"],
        "service_category": rule["domain"].lower(),
        "financial_year": financial_year,
        "period": period,
        "tax_period": period,
        "due_date": due_date,
        "assigned_to": client.get("assigned_accountant") or "",
        "reviewer_id": client.get("responsible_partner") or "",
        "reviewer": client.get("responsible_partner") or "",
        "priority": rule.get("priority", "high"),
        "status": "NOT_STARTED",
        "required_documents": req_docs,
        "checklist": checklist,
        "completion_evidence": {
            "ack_reference": None,
            "filing_date": None,
            "notes": "",
            "attachments": [],
            "submitted_by": None,
            "submitted_at": None,
        },
        "reminder_history": [],
        "source_authority": rule.get("source_authority", ""),
        "source_citation": rule.get("source_citation", ""),
        "compliance_key": compliance_key,
        "history": [
            {
                "status": "NOT_STARTED",
                "changed_at": now.isoformat(),
                "changed_by": str(actor_id),
                "notes": f"Generated from rule {rule['rule_code']} v{rule.get('version', 1)}",
            }
        ],
        "created_at": now,
        "updated_at": now,
    }


async def generate_compliance_tasks(
    db,
    org_id: Any,
    client_id: Optional[str],
    financial_year: str,
    tax_period: Optional[str],
    actor_id: Any,
    *,
    allowed_client_ids: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Generate recurring compliance tasks idempotently for one client or all active org clients."""
    await seed_compliance_rules(db)
    fy_start = parse_fy(financial_year)
    parsed = _parse_tax_period(financial_year, tax_period)

    org_match = {"$in": [org_id, str(org_id)]}
    client_query: dict[str, Any] = {
        "$or": [{"organization_id": org_match}, {"user_id": actor_id}],
        "status": {"$nin": ["inactive", "archived", "deleted"]},
    }
    if client_id:
        if ObjectId.is_valid(client_id):
            client_query["_id"] = ObjectId(client_id)
        else:
            client_query["_id"] = client_id
    elif allowed_client_ids is not None:
        obj_ids = [ObjectId(cid) for cid in allowed_client_ids if ObjectId.is_valid(cid)]
        client_query["_id"] = {"$in": obj_ids}

    clients = await db.clients.find(client_query).to_list(None)
    all_rules = await db.compliance_rules.find({"validation_status": "ACTIVE"}).to_list(None)

    candidates: list[dict[str, Any]] = []

    # 1. Monthly obligations
    for yr, mo in parsed["months"]:
        period_str = f"{yr:04d}-{mo:02d}"
        ref_date = date(yr, mo, 1).isoformat()
        active_rules = _select_active_rules_for_date(all_rules, ref_date)
        for r in active_rules:
            if r.get("frequency") != "monthly":
                continue
            offset = int(r.get("due_month_offset") or 1)
            due_mo = mo + offset
            due_yr = yr + (due_mo - 1) // 12
            due_mo = ((due_mo - 1) % 12) + 1
            due_date = _safe_date(due_yr, due_mo, int(r.get("due_day") or 1)).isoformat()
            for c in clients:
                if _client_matches_rule(c, r):
                    candidates.append(
                        _build_task_document(
                            org_id=org_id,
                            actor_id=actor_id,
                            client=c,
                            rule=r,
                            financial_year=financial_year,
                            period=period_str,
                            due_date=due_date,
                        )
                    )

    # 2. Quarterly obligations (TDS quarterly + Advance Tax installments)
    for q_code in parsed["quarters"]:
        ref_date = _quarter_ref_date(fy_start, q_code)
        active_rules = _select_active_rules_for_date(all_rules, ref_date)
        for r in active_rules:
            if r.get("frequency") != "quarterly":
                continue
            if r.get("quarter_code") and r["quarter_code"] != q_code:
                continue
            due_yr = fy_start + int(r.get("fy_year_offset") or 0)
            due_mo = int(r.get("fixed_month") or _QUARTER_TO_MONTH[q_code])
            due_day = int(r.get("fixed_day") or 15)
            due_date = _safe_date(due_yr, due_mo, due_day).isoformat()
            for c in clients:
                if _client_matches_rule(c, r):
                    candidates.append(
                        _build_task_document(
                            org_id=org_id,
                            actor_id=actor_id,
                            client=c,
                            rule=r,
                            financial_year=financial_year,
                            period=q_code,
                            due_date=due_date,
                        )
                    )

    # 3. Annual obligations (ITR, Tax Audit, ROC, GSTR-9)
    if parsed["include_annual"]:
        fy_end_ref = date(fy_start + 1, 3, 31).isoformat()
        active_rules = _select_active_rules_for_date(all_rules, fy_end_ref)
        annual_period = f"FY{financial_year}"
        for r in active_rules:
            if r.get("frequency") != "annual":
                continue
            due_yr = fy_start + int(r.get("fy_year_offset") or 1)
            due_mo = int(r.get("fixed_month") or 9)
            due_day = int(r.get("fixed_day") or 30)
            due_date = _safe_date(due_yr, due_mo, due_day).isoformat()
            for c in clients:
                if _client_matches_rule(c, r):
                    candidates.append(
                        _build_task_document(
                            org_id=org_id,
                            actor_id=actor_id,
                            client=c,
                            rule=r,
                            financial_year=financial_year,
                            period=annual_period,
                            due_date=due_date,
                        )
                    )

    created: list[dict[str, Any]] = []
    skipped_existing = 0

    for task_doc in candidates:
        existing = await db.tasks.find_one(
            {
                "$or": [
                    {"compliance_key": task_doc["compliance_key"]},
                    {
                        "organization_id": org_match,
                        "client_id": task_doc["client_id"],
                        "rule_code": task_doc["rule_code"],
                        "financial_year": task_doc["financial_year"],
                        "period": task_doc["period"],
                    },
                ]
            }
        )
        if existing is not None:
            skipped_existing += 1
            continue
        res = await db.tasks.insert_one(task_doc)
        task_doc["_id"] = res.inserted_id
        created.append(task_doc)

    return {
        "financial_year": financial_year,
        "tax_period": tax_period or "ANNUAL",
        "clients_evaluated": len(clients),
        "created_count": len(created),
        "skipped_existing": skipped_existing,
        "tasks": created,
    }
