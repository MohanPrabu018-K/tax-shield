"""Pure domain logic for TaxShield Professional advanced modules (Phases 9-10).

Deterministic, side-effect-free helpers only. No AI/LLM anywhere:
- DSC & Credential Vault rules (9.1): expiry buckets & reminders.
- ROC/MCA tracker templates (9.2): form checklists with explicit provenance
  notes (due dates are entered/reviewed per client, never fabricated here).
- Advance Tax (9.3): Section 234C instalment structure & challan validation.
  Interest under 234B/234C is *flagged for computation at filing*, never
  authoritatively computed here.
- Document Intelligence (9.4): deterministic regex extraction from an
  already-extracted text layer. Extracted values are DRAFT until a human
  confirms them; they are never authoritative financial/statutory values.
- Portal sanitization (Phase 10): strips internal-only fields from any
  document before it can reach a client-facing response.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

# ---------------------------------------------------------------------------
# 9.1 DSC & Credential Vault
# ---------------------------------------------------------------------------

DSC_TYPES = ("DSC_CLASS_3_SIGN", "DSC_CLASS_3_ENCRYPT", "OTHER_CREDENTIAL")


def parse_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def expiry_status(expiry: Optional[date], today: Optional[date] = None) -> dict[str, Any]:
    today = today or date.today()
    if expiry is None:
        return {"status": "UNKNOWN", "days_to_expiry": None, "reminder_due": False}
    days = (expiry - today).days
    if days < 0:
        status = "EXPIRED"
    elif days <= 30:
        status = "EXPIRING_30D"
    elif days <= 90:
        status = "EXPIRING_90D"
    else:
        status = "VALID"
    return {"status": status, "days_to_expiry": days, "reminder_due": days <= 30}


# ---------------------------------------------------------------------------
# 9.2 ROC / MCA Compliance Tracker
# ---------------------------------------------------------------------------

MCA_FORM_TEMPLATES: dict[str, dict[str, Any]] = {
    "AOC-4": {
        "title": "Financial Statements Filing (Companies Act Sec 137)",
        "category": "ANNUAL",
        "provenance": "MCA Companies Act 2013 Sec 137; due date is computed from AGM/adoption date per client - verify on MCA portal.",
        "checklist": [
            "Board-approved financial statements",
            "Notice & minutes of AGM adopting accounts",
            "Auditor's report",
            "Board report",
            "DSC of director / authorised signatory active",
            "Challan / SRN recorded after filing",
        ],
    },
    "MGT-7": {
        "title": "Annual Return (Companies Act Sec 92)",
        "category": "ANNUAL",
        "provenance": "MCA Companies Act 2013 Sec 92; verify current due window on MCA portal.",
        "checklist": [
            "Register of members updated",
            "Shareholding pattern reconciled",
            "Board approval for annual return",
            "CS certification where applicable",
            "DSC of director / CS / CFO as applicable",
            "SRN recorded after filing",
        ],
    },
    "MGT-7A": {
        "title": "Annual Return - OPC / Small Company (Sec 92)",
        "category": "ANNUAL",
        "provenance": "MCA Companies Act 2013 Sec 92(1) proviso; verify applicability on MCA portal.",
        "checklist": [
            "Register of members updated",
            "Board approval",
            "DSC active",
            "SRN recorded after filing",
        ],
    },
    "ADT-1": {
        "title": "Intimation of Appointment of Auditor (Sec 139)",
        "category": "EVENT_BASED",
        "provenance": "MCA Companies Act 2013 Sec 139; timeline runs from appointment letter/AGM - verify per event.",
        "checklist": [
            "Appointment letter issued",
            "Auditor consent obtained",
            "Board/shareholder approval recorded",
            "SRN recorded after filing",
        ],
    },
    "DIR-3-KYC": {
        "title": "Director KYC (Companies (Appointment & Qualification) Rules, Rule 12A)",
        "category": "ANNUAL",
        "provenance": "Rule 12A; verify current window/deactivation consequences on MCA portal.",
        "checklist": [
            "DIR-3 KYC / KYC-WEB form prepared",
            "DIN & PAN verified",
            "DSC / OTP verification completed",
            "SRN recorded after filing",
        ],
    },
}

_DIN_RE = re.compile(r"^\d{8}$")
_CIN_RE = re.compile(r"^[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}$", re.IGNORECASE)


def validate_directors(directors: Any) -> list[str]:
    errors: list[str] = []
    if directors is None:
        return errors
    if not isinstance(directors, list):
        return ["directors must be a list"]
    for i, d in enumerate(directors):
        if not isinstance(d, dict):
            errors.append(f"directors[{i}] must be an object")
            continue
        if not str(d.get("name") or "").strip():
            errors.append(f"directors[{i}].name is required")
        din = str(d.get("din") or "").strip()
        if din and not _DIN_RE.match(din):
            errors.append(f"directors[{i}].din must be 8 digits")
    return errors


def validate_cin(cin: Any) -> Optional[str]:
    if cin is None or str(cin).strip() == "":
        return None
    if not _CIN_RE.match(str(cin).strip()):
        return "CIN format looks invalid (expected 21-character CIN, e.g. L17110MH1973PLC019786)"
    return None


def checklist_for_form(form_code: str) -> Optional[dict[str, Any]]:
    tpl = MCA_FORM_TEMPLATES.get(str(form_code).upper())
    if not tpl:
        return None
    return {
        "form_code": str(form_code).upper(),
        "title": tpl["title"],
        "category": tpl["category"],
        "provenance": tpl["provenance"],
        "items": [{"label": label, "done": False, "note": ""} for label in tpl["checklist"]],
    }


# ---------------------------------------------------------------------------
# 9.3 Advance Tax Management (Sec 210/211 structure, Sec 234C instalments)
# ---------------------------------------------------------------------------

# Cumulative percentages of estimated tax payable by each instalment date
# (Section 234C structure). Dates are working statutory instalment dates;
# CBDT notifications prevail - callers must not treat these as filing advice.
ADVANCE_TAX_INSTALMENTS_STANDARD = [
    {"label": "1st instalment", "month_day": (6, 15), "cumulative_percent": 15},
    {"label": "2nd instalment", "month_day": (9, 15), "cumulative_percent": 45},
    {"label": "3rd instalment", "month_day": (12, 15), "cumulative_percent": 75},
    {"label": "4th instalment", "month_day": (3, 15), "cumulative_percent": 100},
]
ADVANCE_TAX_INSTALMENTS_PRESUMPTIVE = [
    {"label": "Presumptive instalment (single)", "month_day": (3, 15), "cumulative_percent": 100},
]

_BSR_RE = re.compile(r"^\d{7}$")
_CHALLAN_SERIAL_RE = re.compile(r"^\d+$")


def _fy_start_year(financial_year: str) -> int:
    m = re.match(r"^(\d{4})", str(financial_year or ""))
    if not m:
        raise ValueError("financial_year must look like '2025-26'")
    return int(m.group(1))


def compute_advance_schedule(estimated_tax: float, financial_year: str, regime: str = "standard") -> list[dict[str, Any]]:
    if estimated_tax is None or float(estimated_tax) < 0:
        raise ValueError("estimated_tax must be non-negative")
    start = _fy_start_year(financial_year)
    table = ADVANCE_TAX_INSTALMENTS_PRESUMPTIVE if str(regime).lower() == "presumptive" else ADVANCE_TAX_INSTALMENTS_STANDARD
    out = []
    for row in table:
        month, day = row["month_day"]
        year = start + 1 if month <= 3 else start
        cumulative_due = round(float(estimated_tax) * row["cumulative_percent"] / 100.0, 2)
        out.append(
            {
                "label": row["label"],
                "due_date": date(year, month, day).isoformat(),
                "cumulative_percent": row["cumulative_percent"],
                "cumulative_due": cumulative_due,
            }
        )
    return out


def validate_challan(challan: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    bsr = str(challan.get("bsr_code") or "").strip()
    if not _BSR_RE.match(bsr):
        errors.append("bsr_code must be 7 digits")
    serial = str(challan.get("challan_serial") or "").strip()
    if not _CHALLAN_SERIAL_RE.match(serial):
        errors.append("challan_serial must be numeric")
    try:
        amount = float(challan.get("amount") or 0)
    except (TypeError, ValueError):
        errors.append("amount must be a number")
        amount = 0
    if amount <= 0:
        errors.append("amount must be positive")
    if parse_date(challan.get("date")) is None:
        errors.append("date is required (YYYY-MM-DD)")
    return errors


def reconcile_advance_tax(schedule: list[dict[str, Any]], challans: list[dict[str, Any]]) -> dict[str, Any]:
    """Cumulative reconciliation per instalment. Interest (234B/234C) is only
    *flagged*, never computed authoritatively from incomplete data."""
    payments = []
    for c in challans:
        d = parse_date(c.get("date"))
        payments.append({"date": d, "amount": float(c.get("amount") or 0)})
    payments.sort(key=lambda p: (p["date"] is None, p["date"] or date.min))
    total_paid = round(sum(p["amount"] for p in payments), 2)
    rows = []
    interest_exposure_flagged = False
    for inst in schedule:
        cutoff = parse_date(inst.get("due_date")) or date.max
        paid_by = round(sum(p["amount"] for p in payments if p["date"] is not None and p["date"] <= cutoff), 2)
        due = float(inst.get("cumulative_due") or 0)
        shortfall = round(max(due - paid_by, 0.0), 2)
        if inst.get("cumulative_percent", 0) >= 100 and shortfall > 0:
            interest_exposure_flagged = True
        rows.append(
            {
                "label": inst.get("label"),
                "due_date": inst.get("due_date"),
                "cumulative_percent": inst.get("cumulative_percent"),
                "cumulative_due": due,
                "paid_by_due_date": paid_by,
                "shortfall": shortfall,
                "status": "PAID" if shortfall == 0 else "SHORTFALL",
            }
        )
    estimated = float(rows[-1]["cumulative_due"]) if rows else 0.0
    return {
        "estimated_tax": estimated,
        "total_challan_paid": total_paid,
        "balance_payable": round(estimated - total_paid, 2),
        "instalments": rows,
        "interest_234b_234c": "FLAGGED_FOR_FILING_COMPUTATION" if interest_exposure_flagged else "NO_SHORTFALL_AT_FINAL_INSTALMENT",
        "challan_verification": "MANUAL_ONLY_NO_BANK_VERIFICATION_INTEGRATION",
    }


# ---------------------------------------------------------------------------
# 9.4 Document Intelligence (deterministic extraction, human-in-the-loop)
# ---------------------------------------------------------------------------

_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_AMOUNT_AFTER = {
    "total_income": re.compile(r"total\s+income[^0-9\-]*([\d,]+\.?\d*)", re.IGNORECASE),
    "tds_deducted": re.compile(r"(?:tds|tax\s+deducted)[^0-9\-]*([\d,]+\.?\d*)", re.IGNORECASE),
    "gross_salary_paid": re.compile(r"gross\s+salary[^0-9\-]*([\d,]+\.?\d*)", re.IGNORECASE),
    "closing_balance": re.compile(r"closing\s+balance[^0-9\-]*([\d,]+\.?\d*)", re.IGNORECASE),
    "opening_balance": re.compile(r"opening\s+balance[^0-9\-]*([\d,]+\.?\d*)", re.IGNORECASE),
    "invoice_total": re.compile(r"(?:invoice\s+total|grand\s+total|total\s+amount)[^0-9\-]*([\d,]+\.?\d*)", re.IGNORECASE),
}
_INVOICE_NO_RE = re.compile(r"invoice\s*(?:no\.?|number|#)?\s*[:\-]?\s*([A-Za-z0-9/\-]+)", re.IGNORECASE)
_ACCOUNT_RE = re.compile(r"(?:account\s*(?:no\.?|number)|a/c\s*no\.?)[^0-9]*(\d{9,18})", re.IGNORECASE)


def _to_amount(raw: str) -> Optional[float]:
    try:
        return round(float(raw.replace(",", "")), 2)
    except (TypeError, ValueError):
        return None


def extract_fields_from_text(text: str, document_type_hint: str = "") -> dict[str, Any]:
    """Deterministic regex extraction. Every field carries a confidence and
    the record stays DRAFT until a human confirms (see pro_api)."""
    text = text or ""
    fields: dict[str, Any] = {}

    def put(name: str, value: Any, confidence: str, evidence: str):
        if value is not None and value != "":
            fields[name] = {"value": value, "confidence": confidence, "evidence": evidence[:120]}

    m = _PAN_RE.search(text)
    if m:
        put("pan", m.group(0), "HIGH", m.group(0))
    m = _GSTIN_RE.search(text)
    if m:
        put("gstin", m.group(0), "HIGH", m.group(0))
    doc_type = (document_type_hint or "").lower()
    if "form16" in doc_type or "salary" in doc_type or "form 16" in text.lower():
        for key in ("total_income", "tds_deducted", "gross_salary_paid"):
            mm = _AMOUNT_AFTER[key].search(text)
            if mm:
                put(key, _to_amount(mm.group(1)), "MEDIUM", mm.group(0))
    if "bank" in doc_type or "statement" in text.lower():
        mm = _ACCOUNT_RE.search(text)
        if mm:
            acct = mm.group(1)
            put("account_number_masked", ("*" * (len(acct) - 4)) + acct[-4:], "MEDIUM", "account number pattern")
        for key in ("opening_balance", "closing_balance"):
            mm2 = _AMOUNT_AFTER[key].search(text)
            if mm2:
                put(key, _to_amount(mm2.group(1)), "MEDIUM", mm2.group(0))
    if "invoice" in doc_type or "invoice" in text.lower():
        mm = _INVOICE_NO_RE.search(text)
        if mm:
            put("invoice_number", mm.group(1).strip(":- "), "MEDIUM", mm.group(0))
        mm2 = _AMOUNT_AFTER["invoice_total"].search(text)
        if mm2:
            put("invoice_total", _to_amount(mm2.group(1)), "MEDIUM", mm2.group(0))
    if not fields:
        # Generic labelled-amount sweep keeps the result honest/sparse.
        for key, rx in _AMOUNT_AFTER.items():
            mm = rx.search(text)
            if mm:
                put(key, _to_amount(mm.group(1)), "LOW", mm.group(0))
    return {
        "fields": fields,
        "field_count": len(fields),
        "authoritative": False,
        "needs_human_confirmation": True,
    }


def extract_text_from_pdf(data: bytes) -> tuple[str, bool]:
    """Best-effort text layer via pypdf. Returns (text, ok). No OCR is faked:
    scanned/image PDFs yield ok=False with an explicit reason upstream."""
    try:
        import io

        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(data))
        parts = []
        for page in reader.pages:
            parts.append(page.extract_text() or "")
        text = "\n".join(parts).strip()
        return text, bool(text)
    except Exception:
        return "", False


def diff_corrections(before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    corrections = []
    keys = set((before or {}).keys()) | set((after or {}).keys())
    for k in sorted(keys):
        old = (before or {}).get(k)
        new = (after or {}).get(k)
        old_v = old.get("value") if isinstance(old, dict) else old
        new_v = new.get("value") if isinstance(new, dict) else new
        if old_v != new_v:
            corrections.append({"field": k, "extracted_value": old_v, "confirmed_value": new_v})
    return corrections


# ---------------------------------------------------------------------------
# Phase 10 portal sanitization
# ---------------------------------------------------------------------------

_INTERNAL_KEY_MARKERS = (
    "internal_note",
    "staff_note",
    "margin",
    "realization",
    "realisation",
    "critique",
    "working_note",
    "cost_price",
    "internal_cost",
    "partner_remark",
    "reviewer_comment_internal",
)


def is_internal_key(key: str) -> bool:
    lk = str(key).lower()
    return any(marker in lk for marker in _INTERNAL_KEY_MARKERS)


def sanitize_client_view(value: Any) -> Any:
    """Recursively drop internal-only fields before client-facing responses."""
    if isinstance(value, dict):
        return {k: sanitize_client_view(v) for k, v in value.items() if not is_internal_key(k)}
    if isinstance(value, list):
        return [sanitize_client_view(v) for v in value]
    return value


# Reminder helper (also usable by comms dispatch / cron later).
def vault_reminders(entries: list[dict[str, Any]], within_days: int = 30, today: Optional[date] = None) -> list[dict[str, Any]]:
    today = today or date.today()
    out = []
    for e in entries:
        exp = parse_date(e.get("expiry_date"))
        st = expiry_status(exp, today)
        if st["days_to_expiry"] is not None and st["days_to_expiry"] <= within_days:
            out.append(
                {
                    "vault_entry_id": str(e.get("_id") or e.get("id") or ""),
                    "label": e.get("label"),
                    "expiry_date": exp.isoformat() if exp else None,
                    "days_to_expiry": st["days_to_expiry"],
                    "status": st["status"],
                }
            )
    return out
