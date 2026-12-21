"""Deterministic Tax Return & Statutory File Preparation Engine (Phase 8).

Zero AI/LLM calls anywhere in calculations.
All calculations delegate to existing deterministic modules:
- `app.rules` (versioned tax slab registry)
- `app.analysis` (`compute_tax_detailed`)
- `app.gst` (`validate_gstin`, `validate_hsn`, `gstr1_summary`, `gstr3b_summary`)
- `app.tds` (`TDS_SECTIONS`, `compute_tds`)
- `app.practice` (`validate_pan`, `validate_tan`)
- `app.tax_periods` (`parse_fy`, `ay_from_fy`, `current_fy`)

Honesty Guardrails:
- Every export carries explicit `disclaimer` and `validation_status`.
- TaxShield NEVER claims direct government portal filing (Income Tax, GSTN, TRACES)
  and NEVER labels an export "portal-ready" when pre-export checks fail.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.analysis import analysis_engine
from app.gst import validate_gstin, validate_hsn
from app.practice import validate_pan, validate_tan
from app.rules import registry as rule_registry
from app.tax_periods import ay_from_fy, current_fy, parse_fy
from app.tds import TDS_SECTIONS

DISCLAIMER = (
    "PREPARATION_DRAFT_ONLY — Practitioner must validate against official government "
    "schema/utility before filing; TaxShield does NOT perform direct government portal submission."
)

VALIDATION_STATUS_VALID = "VALIDATED_DRAFT_ONLY"
VALIDATION_STATUS_INVALID = "VALIDATION_FAILED"

EXPORT_TYPES: tuple[str, ...] = (
    "ITR_JSON",
    "TDS_FVU",
    "GSTR1_JSON",
    "GSTR3B_JSON",
    "GSTR9_SUMMARY",
    "GSTR9C_RECON",
    "FORM_3CD_WORKPAPER",
)

GST_EXPORT_TYPES = {"GSTR1_JSON", "GSTR3B_JSON", "GSTR9_SUMMARY", "GSTR9C_RECON"}
TDS_EXPORT_TYPES = {"TDS_FVU"}
TAX_EXPORT_TYPES = {"ITR_JSON", "FORM_3CD_WORKPAPER"}

_BSR_RE = re.compile(r"^\d{7}$")
_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FP_RE = re.compile(r"^(0[1-9]|1[0-2])(20\d{2})$")
_TDS_DEDUCTEE_SPECIAL_PANS = {"PANNOTAVBL", "PANAPPLIED", "PANINVALID"}
_VALID_QUARTERS = {"Q1", "Q2", "Q3", "Q4"}
_VALID_TDS_FORMS = {"24Q", "26Q", "27Q"}
_VALID_ITR_FORMS = {"ITR-1", "ITR-3", "ITR-4"}
_EXTRA_TDS_SECTIONS = {"194I", "194C", "194J", "195", "194IA", "194IB", "194M", "194N", "194O"}


def _r(val: Any) -> float:
    try:
        return round(float(val or 0.0), 2)
    except (TypeError, ValueError):
        return 0.0


def _parse_non_negative(val: Any, field: str, errors: list[dict[str, Any]], default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        errors.append({"field": field, "code": "INVALID_NUMBER", "message": f"{field} must be a valid number"})
        return 0.0
    if num < 0:
        errors.append({"field": field, "code": "NEGATIVE_VALUE", "message": f"{field} must be non-negative"})
        return 0.0
    return round(num, 2)


def _validate_fy_field(raw_fy: Optional[str], errors: list[dict[str, Any]]) -> str:
    fy = (raw_fy or current_fy()).strip()
    try:
        parse_fy(fy)
    except ValueError as e:
        errors.append({"field": "financial_year", "code": "INVALID_FY", "message": str(e)})
    return fy


def _validate_fp_field(raw_fp: Optional[str], field: str, errors: list[dict[str, Any]]) -> str:
    fp = (raw_fp or "").strip()
    if not fp:
        errors.append({"field": field, "code": "MISSING_TAX_PERIOD", "message": f"{field} (MMYYYY) is required"})
        return ""
    if not _FP_RE.match(fp):
        errors.append(
            {
                "field": field,
                "code": "INVALID_TAX_PERIOD",
                "message": f"{field} must be in MMYYYY format (e.g. '102024'), got {fp!r}",
            }
        )
    return fp


def _payload_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _make_result(
    *,
    export_type: str,
    financial_year: str,
    tax_period: str,
    schema_version: str,
    errors: list[dict[str, Any]],
    source_refs: dict[str, Any],
    payload: dict[str, Any],
    file_format: str = "json",
) -> dict[str, Any]:
    passed = len(errors) == 0
    return {
        "export_type": export_type,
        "financial_year": financial_year,
        "tax_period": tax_period,
        "schema_version": schema_version,
        "file_format": file_format,
        "validation_passed": passed,
        "validation_status": VALIDATION_STATUS_VALID if passed else VALIDATION_STATUS_INVALID,
        "validation_errors": errors,
        "source_refs": source_refs,
        "payload": payload,
        "disclaimer": DISCLAIMER,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# 1. ITR_JSON (ITR-1 / ITR-3 / ITR-4)
# ---------------------------------------------------------------------------

def prepare_itr_json(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    tax_period = (data.get("tax_period") or fy).strip()

    try:
        expected_ay = ay_from_fy(fy)
    except ValueError:
        expected_ay = ""

    ay = (data.get("assessment_year") or expected_ay).strip()
    if expected_ay and ay != expected_ay:
        errors.append(
            {
                "field": "assessment_year",
                "code": "AY_FY_MISMATCH",
                "message": f"Assessment year {ay!r} does not match financial year {fy!r} (expected {expected_ay!r})",
            }
        )

    pan = (data.get("pan") or c.get("pan") or "").strip().upper()
    if not validate_pan(pan):
        errors.append(
            {
                "field": "pan",
                "code": "INVALID_PAN",
                "message": f"Valid 10-character PAN is required (got {pan!r})",
            }
        )

    raw_regime = data.get("regime")
    if raw_regime is not None and str(raw_regime).strip().lower() not in ("old", "new"):
        errors.append(
            {
                "field": "regime",
                "code": "INVALID_REGIME",
                "message": f"Tax regime must be 'old' or 'new' (got {raw_regime!r})",
            }
        )
        regime = "new"
    else:
        regime = str(raw_regime or c.get("preferred_tax_regime") or "new").strip().lower()
        if regime not in ("old", "new"):
            regime = "new"

    entity_type = (data.get("entity_type") or c.get("entity_type") or "individual").strip().lower()
    raw_form = (data.get("itr_form") or "").strip().upper()
    if raw_form:
        if raw_form not in _VALID_ITR_FORMS:
            errors.append(
                {
                    "field": "itr_form",
                    "code": "UNSUPPORTED_ITR_FORM",
                    "message": f"Supported preparation forms are {sorted(_VALID_ITR_FORMS)}, got {raw_form!r}",
                }
            )
            itr_form = "ITR-1"
        else:
            itr_form = raw_form
    else:
        if data.get("presumptive") or entity_type == "presumptive":
            itr_form = "ITR-4"
        elif entity_type in ("proprietorship", "partnership", "llp"):
            itr_form = "ITR-3"
        else:
            itr_form = "ITR-1"

    salary = _parse_non_negative(data.get("salary", data.get("salary_income", 0)), "salary", errors)
    house_property = _parse_non_negative(data.get("house_property", 0), "house_property", errors)
    business_income = _parse_non_negative(
        data.get("business_income", data.get("business_profit", 0)), "business_income", errors
    )
    other_sources = _parse_non_negative(data.get("other_sources", 0), "other_sources", errors)
    presumptive_turnover = _parse_non_negative(data.get("presumptive_turnover", 0), "presumptive_turnover", errors)

    if itr_form == "ITR-4" and business_income == 0 and presumptive_turnover > 0:
        rate_pct = _parse_non_negative(data.get("presumptive_rate_pct", 8.0), "presumptive_rate_pct", errors, 8.0)
        business_income = round(presumptive_turnover * rate_pct / 100.0, 2)

    gross_total_income = round(salary + house_property + business_income + other_sources, 2)
    deductions = _parse_non_negative(data.get("deductions", 0), "deductions", errors)
    taxable_income = round(max(0.0, gross_total_income - deductions), 2)

    tds_paid = _parse_non_negative(data.get("tds_paid", 0), "tds_paid", errors)
    advance_tax_paid = _parse_non_negative(data.get("advance_tax_paid", 0), "advance_tax_paid", errors)
    self_assessment_tax_paid = _parse_non_negative(
        data.get("self_assessment_tax_paid", 0), "self_assessment_tax_paid", errors
    )
    total_taxes_paid = round(tds_paid + advance_tax_paid + self_assessment_tax_paid, 2)

    # 100% deterministic calculation from analysis_engine + rules.py
    detailed = analysis_engine.compute_tax_detailed(taxable_income, regime)
    active_rule = rule_registry.active()
    tax_after_rebate = round(max(0.0, detailed["base"] - detailed["rebate"]), 2)
    total_liability = round(tax_after_rebate + detailed["surcharge"] + detailed["cess"], 2)
    net_payable = round(max(0.0, total_liability - total_taxes_paid), 2)
    refund_due = round(max(0.0, total_taxes_paid - total_liability), 2)

    form_key = f"Form_{itr_form.replace('-', '')}"
    schema_version = "ITR-SCHEMA-PREP-2025.1"

    payload: dict[str, Any] = {
        "SchemaVer": schema_version,
        "FormName": itr_form,
        form_key: {
            "FormName": itr_form,
            "Description": f"Income Tax Return Preparation JSON ({itr_form}) — Draft Only",
            "AssessmentYear": ay,
            "FinancialYear": fy,
            "SchemaVer": schema_version,
        },
        "PersonalInfo": {
            "AssesseeName": (data.get("assessee_name") or c.get("name") or "Assessee").strip(),
            "PAN": pan,
            "EntityType": entity_type,
            "FinancialYear": fy,
            "AssessmentYear": ay,
            "TaxPeriod": tax_period,
            "Regime": regime,
            "OptOutNewRegime115BAC": regime == "old",
        },
        "IncomeDeductions": {
            "Salary": salary,
            "IncomeFromHouseProperty": house_property,
            "BusinessOrProfession": business_income,
            "PresumptiveTurnover": presumptive_turnover if itr_form == "ITR-4" else 0.0,
            "IncomeFromOtherSources": other_sources,
            "GrossTotalIncome": gross_total_income,
            "TotalChapVIADeductions": deductions,
            "TaxableIncome": taxable_income,
        },
        "TaxComputation": {
            "TotalTaxPayableOnTI": detailed["base"],
            "Rebate87A": detailed["rebate"],
            "TaxAfterRebate": tax_after_rebate,
            "Surcharge": detailed["surcharge"],
            "HealthAndEducationCess": detailed["cess"],
            "TotalTaxLiability": total_liability,
            "RuleVersion": active_rule.get("version", 1),
            "RuleChecksum": active_rule.get("checksum", ""),
        },
        "TaxPaid": {
            "TDS": tds_paid,
            "AdvanceTax": advance_tax_paid,
            "SelfAssessmentTax": self_assessment_tax_paid,
            "TotalTaxesPaid": total_taxes_paid,
            "BalTaxPayable": net_payable,
            "RefundDue": refund_due,
        },
        "Disclaimer": DISCLAIMER,
    }

    refs = dict(source_refs or {})
    refs.setdefault("rule_version", active_rule.get("version", 1))
    refs.setdefault("rule_checksum", active_rule.get("checksum", ""))
    refs.setdefault("itr_form", itr_form)
    refs.setdefault("regime", regime)

    return _make_result(
        export_type="ITR_JSON",
        financial_year=fy,
        tax_period=tax_period,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=payload,
        file_format="json",
    )


# ---------------------------------------------------------------------------
# 2. TDS_FVU (Form 24Q / 26Q / 27Q FVU-ready delimited batch)
# ---------------------------------------------------------------------------

def _is_valid_tds_section(section: str) -> bool:
    sec = (section or "").strip().upper()
    return sec in TDS_SECTIONS or sec in _EXTRA_TDS_SECTIONS


def prepare_tds_fvu(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    quarter = (data.get("quarter") or "").strip().upper()
    if not quarter:
        raw_tp = (data.get("tax_period") or "").strip().upper()
        for q in _VALID_QUARTERS:
            if q in raw_tp:
                quarter = q
                break
    if quarter not in _VALID_QUARTERS:
        errors.append(
            {
                "field": "quarter",
                "code": "INVALID_QUARTER",
                "message": f"Quarter must be one of {sorted(_VALID_QUARTERS)} (got {quarter!r})",
            }
        )
    tax_period = (data.get("tax_period") or (f"{fy}-{quarter}" if quarter else fy)).strip()

    form_type = (data.get("form_type") or "26Q").strip().upper()
    if form_type not in _VALID_TDS_FORMS:
        errors.append(
            {
                "field": "form_type",
                "code": "INVALID_TDS_FORM",
                "message": f"Form type must be one of {sorted(_VALID_TDS_FORMS)} (got {form_type!r})",
            }
        )

    tan = (data.get("tan") or c.get("tan") or "").strip().upper()
    if not validate_tan(tan):
        errors.append(
            {
                "field": "tan",
                "code": "INVALID_TAN",
                "message": f"Valid 10-character TAN is required (got {tan!r})",
            }
        )

    deductor_pan = (data.get("deductor_pan") or c.get("pan") or "").strip().upper()
    if deductor_pan and not validate_pan(deductor_pan):
        errors.append(
            {
                "field": "deductor_pan",
                "code": "INVALID_PAN",
                "message": f"Invalid deductor PAN: {deductor_pan!r}",
            }
        )

    challans = data.get("challans") or []
    deductees = data.get("deductees") or []

    if not challans and not deductees:
        errors.append(
            {
                "field": "challans",
                "code": "EMPTY_TDS_BATCH",
                "message": "At least one challan or deductee record is required to prepare TDS FVU batch",
            }
        )

    cd_records: list[dict[str, Any]] = []
    total_challan_deposited = 0.0
    for idx, ch in enumerate(challans, start=1):
        bsr = str(ch.get("bsr_code") or "").strip()
        if not _BSR_RE.match(bsr):
            errors.append(
                {
                    "field": f"challans[{idx - 1}].bsr_code",
                    "code": "INVALID_BSR_CODE",
                    "message": f"Challan #{idx} BSR code must be 7 digits (got {bsr!r})",
                }
            )
        ch_date = str(ch.get("challan_date") or "").strip()[:10]
        if not _DATE_ISO_RE.match(ch_date):
            errors.append(
                {
                    "field": f"challans[{idx - 1}].challan_date",
                    "code": "INVALID_CHALLAN_DATE",
                    "message": f"Challan #{idx} date must be YYYY-MM-DD (got {ch_date!r})",
                }
            )
        else:
            try:
                datetime.strptime(ch_date, "%Y-%m-%d")
            except ValueError:
                errors.append(
                    {
                        "field": f"challans[{idx - 1}].challan_date",
                        "code": "INVALID_CHALLAN_DATE",
                        "message": f"Challan #{idx} calendar date is invalid: {ch_date!r}",
                    }
                )
        serial = str(ch.get("challan_serial") or "").strip()
        if not serial:
            errors.append(
                {
                    "field": f"challans[{idx - 1}].challan_serial",
                    "code": "MISSING_CHALLAN_SERIAL",
                    "message": f"Challan #{idx} serial number is required",
                }
            )
        sec = str(ch.get("section") or "").strip().upper()
        if sec and not _is_valid_tds_section(sec):
            errors.append(
                {
                    "field": f"challans[{idx - 1}].section",
                    "code": "INVALID_TDS_SECTION",
                    "message": f"Challan #{idx} unsupported TDS section {sec!r}",
                }
            )
        tds_amt = _parse_non_negative(ch.get("tds_amount", 0), f"challans[{idx - 1}].tds_amount", errors)
        surcharge = _parse_non_negative(ch.get("surcharge", 0), f"challans[{idx - 1}].surcharge", errors)
        cess = _parse_non_negative(ch.get("cess", 0), f"challans[{idx - 1}].cess", errors)
        interest = _parse_non_negative(ch.get("interest", 0), f"challans[{idx - 1}].interest", errors)
        computed_total = round(tds_amt + surcharge + cess + interest, 2)
        dep = _parse_non_negative(
            ch.get("total_deposited", computed_total), f"challans[{idx - 1}].total_deposited", errors
        )
        if ch.get("total_deposited") is not None and abs(dep - computed_total) > 1.0:
            errors.append(
                {
                    "field": f"challans[{idx - 1}].total_deposited",
                    "code": "CHALLAN_TOTAL_MISMATCH",
                    "message": f"Challan #{idx} total_deposited ({dep}) != sum of components ({computed_total})",
                }
            )
        total_challan_deposited = round(total_challan_deposited + dep, 2)
        cd_records.append(
            {
                "record_type": "CD",
                "line_no": idx,
                "challan_serial": serial,
                "bsr_code": bsr,
                "challan_date": ch_date,
                "section": sec or "194J",
                "tds_amount": tds_amt,
                "surcharge": surcharge,
                "cess": cess,
                "interest": interest,
                "total_deposited": dep,
            }
        )

    dd_records: list[dict[str, Any]] = []
    total_payment_amount = 0.0
    total_tds_deducted = 0.0
    for idx, d in enumerate(deductees, start=1):
        d_pan = str(d.get("pan") or d.get("deductee_pan") or "").strip().upper()
        if not (validate_pan(d_pan) or d_pan in _TDS_DEDUCTEE_SPECIAL_PANS):
            errors.append(
                {
                    "field": f"deductees[{idx - 1}].pan",
                    "code": "INVALID_DEDUCTEE_PAN",
                    "message": f"Deductee #{idx} invalid PAN {d_pan!r}",
                }
            )
        sec = str(d.get("section") or "").strip().upper()
        if not _is_valid_tds_section(sec):
            errors.append(
                {
                    "field": f"deductees[{idx - 1}].section",
                    "code": "INVALID_TDS_SECTION",
                    "message": f"Deductee #{idx} invalid TDS section {sec!r}",
                }
            )
        amt_paid = _parse_non_negative(
            d.get("amount_paid", d.get("amount", 0)), f"deductees[{idx - 1}].amount_paid", errors
        )
        tds_ded = _parse_non_negative(
            d.get("tds_deducted", d.get("tds", 0)), f"deductees[{idx - 1}].tds_deducted", errors
        )
        if tds_ded > amt_paid:
            errors.append(
                {
                    "field": f"deductees[{idx - 1}].tds_deducted",
                    "code": "TDS_EXCEEDS_PAYMENT",
                    "message": f"Deductee #{idx} TDS deducted ({tds_ded}) exceeds payment amount ({amt_paid})",
                }
            )
        pay_date = str(d.get("payment_date") or "").strip()[:10]
        if pay_date and not _DATE_ISO_RE.match(pay_date):
            errors.append(
                {
                    "field": f"deductees[{idx - 1}].payment_date",
                    "code": "INVALID_PAYMENT_DATE",
                    "message": f"Deductee #{idx} payment_date must be YYYY-MM-DD",
                }
            )
        total_payment_amount = round(total_payment_amount + amt_paid, 2)
        total_tds_deducted = round(total_tds_deducted + tds_ded, 2)
        dd_records.append(
            {
                "record_type": "DD",
                "line_no": idx,
                "challan_serial": str(d.get("challan_serial") or (cd_records[0]["challan_serial"] if cd_records else "")).strip(),
                "pan": d_pan,
                "name": str(d.get("name") or d.get("deductee") or f"Deductee-{idx}").strip(),
                "section": sec,
                "payment_date": pay_date,
                "amount_paid": amt_paid,
                "tds_deducted": tds_ded,
                "rate": _r(d.get("rate", 0)),
            }
        )

    if cd_records and dd_records and total_tds_deducted - total_challan_deposited > 1.0:
        errors.append(
            {
                "field": "control_totals",
                "code": "CHALLAN_SHORTFALL",
                "message": (
                    f"Total TDS deducted across deductees ({total_tds_deducted}) exceeds "
                    f"challan deposits ({total_challan_deposited})"
                ),
            }
        )

    deductor_name = (data.get("deductor_name") or c.get("name") or "Deductor").strip()
    schema_version = "NSDL-FVU-PREP-8.6"
    prep_date = datetime.now(timezone.utc).strftime("%d%m%Y")

    fh_line = f"1^FH^NS1^R^{prep_date}^1^D^{tan}^{len(cd_records)}^{schema_version}"
    bh_line = (
        f"2^BH^1^{len(cd_records)}^{form_type}^{fy.replace('-', '')}^{quarter}^"
        f"{tan}^{deductor_pan}^{deductor_name}^{total_challan_deposited:.2f}^{total_tds_deducted:.2f}"
    )
    fvu_lines = [fh_line, bh_line]
    for cd in cd_records:
        fvu_lines.append(
            f"3^CD^1^{cd['line_no']}^{cd['section']}^{cd['tds_amount']:.2f}^{cd['surcharge']:.2f}^"
            f"{cd['cess']:.2f}^{cd['interest']:.2f}^{cd['total_deposited']:.2f}^"
            f"{cd['challan_serial']}^{cd['bsr_code']}^{cd['challan_date'].replace('-', '')}"
        )
    for dd in dd_records:
        fvu_lines.append(
            f"4^DD^1^{dd['line_no']}^{dd['challan_serial']}^{dd['pan']}^{dd['name']}^"
            f"{dd['section']}^{dd['payment_date'].replace('-', '')}^{dd['amount_paid']:.2f}^"
            f"{dd['tds_deducted']:.2f}^{dd['rate']:.2f}"
        )

    fvu_text = "\n".join(fvu_lines) + "\n"
    control_totals = {
        "challan_count": len(cd_records),
        "deductee_count": len(dd_records),
        "total_challan_deposited": total_challan_deposited,
        "total_payment_amount": total_payment_amount,
        "total_tds_deducted": total_tds_deducted,
    }
    payload = {
        "schema_version": schema_version,
        "form_type": form_type,
        "tan": tan,
        "deductor_pan": deductor_pan,
        "deductor_name": deductor_name,
        "financial_year": fy,
        "quarter": quarter,
        "records": {
            "FH": fh_line,
            "BH": bh_line,
            "CD": cd_records,
            "DD": dd_records,
        },
        "control_totals": control_totals,
        "fvu_text": fvu_text,
        "disclaimer": DISCLAIMER,
    }

    refs = dict(source_refs or {})
    refs.setdefault("form_type", form_type)
    refs.setdefault("challan_count", len(cd_records))
    refs.setdefault("deductee_count", len(dd_records))

    return _make_result(
        export_type="TDS_FVU",
        financial_year=fy,
        tax_period=tax_period,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=payload,
        file_format="txt",
    )


# ---------------------------------------------------------------------------
# 3. GSTR1_JSON (GSTN GSTR-1 Schema Preparation)
# ---------------------------------------------------------------------------

def prepare_gstr1_json(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    gstin = (data.get("gstin") or c.get("gstin") or "").strip().upper()
    g_check = validate_gstin(gstin)
    if not g_check.get("valid"):
        errors.append(
            {
                "field": "gstin",
                "code": "INVALID_GSTIN",
                "message": f"Invalid supplier GSTIN {gstin!r}: {g_check.get('reason')}",
            }
        )

    fp = _validate_fp_field(data.get("fp") or data.get("tax_period"), "fp", errors)
    invoices = data.get("invoices") or []
    cdnr_inputs = data.get("cdnr") or data.get("credit_debit_notes") or []

    b2b_grouped: dict[str, list[dict[str, Any]]] = {}
    b2cs_grouped: dict[tuple[str, str, float], dict[str, Any]] = {}
    hsn_grouped: dict[tuple[str, float], dict[str, Any]] = {}

    total_taxable = 0.0
    total_cgst = 0.0
    total_sgst = 0.0
    total_igst = 0.0
    total_cess = 0.0

    supplier_state = gstin[:2] if len(gstin) >= 2 and gstin[:2].isdigit() else "27"

    for idx, inv in enumerate(invoices, start=1):
        inum = str(inv.get("invoice_number") or inv.get("number") or "").strip()
        if not inum:
            errors.append(
                {
                    "field": f"invoices[{idx - 1}].invoice_number",
                    "code": "MISSING_INVOICE_NUMBER",
                    "message": f"Invoice #{idx} is missing invoice_number",
                }
            )
        idt = str(inv.get("invoice_date") or inv.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10]
        buyer_gstin = str(inv.get("buyer_gstin") or inv.get("ctin") or "").strip().upper()
        if buyer_gstin:
            bg = validate_gstin(buyer_gstin)
            if not bg.get("valid"):
                errors.append(
                    {
                        "field": f"invoices[{idx - 1}].buyer_gstin",
                        "code": "INVALID_BUYER_GSTIN",
                        "message": f"Invoice {inum or idx} invalid buyer GSTIN {buyer_gstin!r}: {bg.get('reason')}",
                    }
                )
        pos = str(inv.get("place_of_supply") or (buyer_gstin[:2] if len(buyer_gstin) >= 2 else supplier_state)).zfill(2)
        items = inv.get("items") or []
        if not items:
            # Allow flat invoice shape
            items = [
                {
                    "hsn": inv.get("hsn", ""),
                    "taxable_value": inv.get("taxable_value", 0),
                    "gst_rate": inv.get("gst_rate", 18),
                    "cgst": inv.get("cgst", 0),
                    "sgst": inv.get("sgst", 0),
                    "igst": inv.get("igst", 0),
                    "cess": inv.get("cess", 0),
                    "qty": inv.get("qty", 1),
                }
            ]

        inv_total_val = 0.0
        inv_itms: list[dict[str, Any]] = []
        for i_idx, it in enumerate(items, start=1):
            hsn = str(it.get("hsn") or "").strip()
            if hsn and not validate_hsn(hsn):
                errors.append(
                    {
                        "field": f"invoices[{idx - 1}].items[{i_idx - 1}].hsn",
                        "code": "INVALID_HSN",
                        "message": f"Invoice {inum or idx} item #{i_idx} invalid HSN {hsn!r} (4, 6, or 8 digits required)",
                    }
                )
            txval = _parse_non_negative(
                it.get("taxable_value", 0), f"invoices[{idx - 1}].items[{i_idx - 1}].taxable_value", errors
            )
            rt = _parse_non_negative(it.get("gst_rate", 0), f"invoices[{idx - 1}].items[{i_idx - 1}].gst_rate", errors)
            cgst = _parse_non_negative(it.get("cgst", 0), f"invoices[{idx - 1}].items[{i_idx - 1}].cgst", errors)
            sgst = _parse_non_negative(it.get("sgst", 0), f"invoices[{idx - 1}].items[{i_idx - 1}].sgst", errors)
            igst = _parse_non_negative(it.get("igst", 0), f"invoices[{idx - 1}].items[{i_idx - 1}].igst", errors)
            csamt = _parse_non_negative(it.get("cess", 0), f"invoices[{idx - 1}].items[{i_idx - 1}].cess", errors)

            if igst > 0 and (cgst > 0 or sgst > 0):
                errors.append(
                    {
                        "field": f"invoices[{idx - 1}].items[{i_idx - 1}]",
                        "code": "TAX_SPLIT_CONFLICT",
                        "message": f"Invoice {inum or idx} cannot mix IGST with CGST/SGST on the same line",
                    }
                )
            if (cgst > 0 or sgst > 0) and abs(cgst - sgst) > 1.0:
                errors.append(
                    {
                        "field": f"invoices[{idx - 1}].items[{i_idx - 1}]",
                        "code": "CGST_SGST_MISMATCH",
                        "message": f"Invoice {inum or idx} CGST ({cgst}) and SGST ({sgst}) must be equal",
                    }
                )

            total_taxable = round(total_taxable + txval, 2)
            total_cgst = round(total_cgst + cgst, 2)
            total_sgst = round(total_sgst + sgst, 2)
            total_igst = round(total_igst + igst, 2)
            total_cess = round(total_cess + csamt, 2)
            inv_total_val = round(inv_total_val + txval + cgst + sgst + igst + csamt, 2)

            itm_det: dict[str, Any] = {"rt": rt, "txval": txval, "csamt": csamt}
            if igst > 0 or pos != supplier_state:
                itm_det["iamt"] = igst
            else:
                itm_det["camt"] = cgst
                itm_det["samt"] = sgst
            inv_itms.append({"num": i_idx * 100 + 1, "itm_det": itm_det})

            if not buyer_gstin:
                sply_ty = "INTER" if (igst > 0 or pos != supplier_state) else "INTRA"
                b_key = (sply_ty, pos, rt)
                bucket = b2cs_grouped.setdefault(
                    b_key,
                    {
                        "sply_ty": sply_ty,
                        "pos": pos,
                        "typ": "OE",
                        "rt": rt,
                        "txval": 0.0,
                        "camt": 0.0,
                        "samt": 0.0,
                        "iamt": 0.0,
                        "csamt": 0.0,
                    },
                )
                bucket["txval"] = round(bucket["txval"] + txval, 2)
                bucket["camt"] = round(bucket["camt"] + cgst, 2)
                bucket["samt"] = round(bucket["samt"] + sgst, 2)
                bucket["iamt"] = round(bucket["iamt"] + igst, 2)
                bucket["csamt"] = round(bucket["csamt"] + csamt, 2)

            hsn_key = (hsn or "998314", rt)
            hb = hsn_grouped.setdefault(
                hsn_key,
                {
                    "num": len(hsn_grouped) + 1,
                    "hsn_sc": hsn or "998314",
                    "uqc": "OTH",
                    "qty": 0.0,
                    "rt": rt,
                    "txval": 0.0,
                    "iamt": 0.0,
                    "camt": 0.0,
                    "samt": 0.0,
                    "csamt": 0.0,
                },
            )
            hb["qty"] = round(hb["qty"] + _r(it.get("qty", 1)), 2)
            hb["txval"] = round(hb["txval"] + txval, 2)
            hb["iamt"] = round(hb["iamt"] + igst, 2)
            hb["camt"] = round(hb["camt"] + cgst, 2)
            hb["samt"] = round(hb["samt"] + sgst, 2)
            hb["csamt"] = round(hb["csamt"] + csamt, 2)

        if buyer_gstin:
            b2b_grouped.setdefault(buyer_gstin, []).append(
                {
                    "inum": inum,
                    "idt": idt,
                    "val": inv_total_val,
                    "pos": pos,
                    "rchrg": "Y" if inv.get("reverse_charge") else "N",
                    "inv_typ": "R",
                    "itms": inv_itms,
                }
            )

    cdnr_grouped: dict[str, list[dict[str, Any]]] = {}
    for c_idx, note in enumerate(cdnr_inputs, start=1):
        ctin = str(note.get("buyer_gstin") or note.get("ctin") or "").strip().upper()
        if ctin:
            cg = validate_gstin(ctin)
            if not cg.get("valid"):
                errors.append(
                    {
                        "field": f"cdnr[{c_idx - 1}].ctin",
                        "code": "INVALID_BUYER_GSTIN",
                        "message": f"CDNR #{c_idx} invalid GSTIN {ctin!r}",
                    }
                )
        nt_num = str(note.get("note_number") or note.get("nt_num") or "").strip()
        if not nt_num:
            errors.append(
                {
                    "field": f"cdnr[{c_idx - 1}].nt_num",
                    "code": "MISSING_NOTE_NUMBER",
                    "message": f"CDNR #{c_idx} is missing note_number",
                }
            )
        ntty = str(note.get("note_type") or note.get("ntty") or "C").strip().upper()
        txval = _parse_non_negative(note.get("taxable_value", 0), f"cdnr[{c_idx - 1}].taxable_value", errors)
        rt = _parse_non_negative(note.get("gst_rate", 18), f"cdnr[{c_idx - 1}].gst_rate", errors)
        cgst = _parse_non_negative(note.get("cgst", 0), f"cdnr[{c_idx - 1}].cgst", errors)
        sgst = _parse_non_negative(note.get("sgst", 0), f"cdnr[{c_idx - 1}].sgst", errors)
        igst = _parse_non_negative(note.get("igst", 0), f"cdnr[{c_idx - 1}].igst", errors)
        cdnr_grouped.setdefault(ctin or "UNREGISTERED", []).append(
            {
                "ntty": ntty,
                "nt_num": nt_num,
                "nt_dt": str(note.get("note_date") or note.get("nt_dt") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))[:10],
                "val": round(txval + cgst + sgst + igst, 2),
                "itms": [{"num": 1, "itm_det": {"rt": rt, "txval": txval, "iamt": igst, "camt": cgst, "samt": sgst}}],
            }
        )

    b2b = [{"ctin": k, "inv": v} for k, v in sorted(b2b_grouped.items())]
    b2cs = list(b2cs_grouped.values())
    cdnr = [{"ctin": k, "nt": v} for k, v in sorted(cdnr_grouped.items())]
    hsn_data = list(hsn_grouped.values())

    schema_version = "GSTN-GSTR1-PREP-3.0"
    core_payload = {
        "gstin": gstin,
        "fp": fp,
        "version": "GST3.0.4",
        "b2b": b2b,
        "b2cs": b2cs,
        "cdnr": cdnr,
        "hsn": {"data": hsn_data},
    }
    core_payload["hash"] = _payload_hash(core_payload)
    core_payload["summary"] = {
        "invoice_count": len(invoices),
        "cdnr_count": len(cdnr_inputs),
        "total_taxable": total_taxable,
        "total_cgst": total_cgst,
        "total_sgst": total_sgst,
        "total_igst": total_igst,
        "total_cess": total_cess,
        "total_tax": round(total_cgst + total_sgst + total_igst + total_cess, 2),
    }
    core_payload["disclaimer"] = DISCLAIMER

    refs = dict(source_refs or {})
    refs.setdefault("invoice_count", len(invoices))
    refs.setdefault("b2b_recipients", len(b2b))
    refs.setdefault("b2cs_buckets", len(b2cs))

    return _make_result(
        export_type="GSTR1_JSON",
        financial_year=fy,
        tax_period=fp,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=core_payload,
        file_format="json",
    )


# ---------------------------------------------------------------------------
# 4. GSTR3B_JSON (GSTN GSTR-3B Schema Preparation)
# ---------------------------------------------------------------------------

def prepare_gstr3b_json(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    gstin = (data.get("gstin") or c.get("gstin") or "").strip().upper()
    g_check = validate_gstin(gstin)
    if not g_check.get("valid"):
        errors.append(
            {
                "field": "gstin",
                "code": "INVALID_GSTIN",
                "message": f"Invalid taxpayer GSTIN {gstin!r}: {g_check.get('reason')}",
            }
        )

    ret_period = _validate_fp_field(data.get("ret_period") or data.get("tax_period"), "ret_period", errors)

    sup = data.get("sup_details") or {}
    osup = sup.get("osup_det") or data.get("outward_taxable") or {}
    osup_txval = _parse_non_negative(osup.get("txval", data.get("outward_taxable_value", 0)), "osup_det.txval", errors)
    osup_iamt = _parse_non_negative(osup.get("iamt", data.get("outward_igst", 0)), "osup_det.iamt", errors)
    osup_camt = _parse_non_negative(osup.get("camt", data.get("outward_cgst", 0)), "osup_det.camt", errors)
    osup_samt = _parse_non_negative(osup.get("samt", data.get("outward_sgst", 0)), "osup_det.samt", errors)
    osup_csamt = _parse_non_negative(osup.get("csamt", data.get("outward_cess", 0)), "osup_det.csamt", errors)

    if abs(osup_camt - osup_samt) > 1.0:
        errors.append(
            {
                "field": "sup_details.osup_det",
                "code": "CGST_SGST_MISMATCH",
                "message": f"Outward CGST ({osup_camt}) and SGST ({osup_samt}) must match for intra-state supplies",
            }
        )

    osup_zero_txval = _parse_non_negative((sup.get("osup_zero") or {}).get("txval", 0), "osup_zero.txval", errors)
    osup_zero_iamt = _parse_non_negative((sup.get("osup_zero") or {}).get("iamt", 0), "osup_zero.iamt", errors)
    osup_nil = _parse_non_negative((sup.get("osup_nil_exmp") or {}).get("txval", 0), "osup_nil_exmp.txval", errors)
    isup_rev = sup.get("isup_rev") or {}
    rev_txval = _parse_non_negative(isup_rev.get("txval", 0), "isup_rev.txval", errors)
    rev_iamt = _parse_non_negative(isup_rev.get("iamt", 0), "isup_rev.iamt", errors)
    rev_camt = _parse_non_negative(isup_rev.get("camt", 0), "isup_rev.camt", errors)
    rev_samt = _parse_non_negative(isup_rev.get("samt", 0), "isup_rev.samt", errors)
    osup_nongst = _parse_non_negative((sup.get("osup_nongst") or {}).get("txval", 0), "osup_nongst.txval", errors)

    # 4. Eligible ITC
    itc_in = data.get("itc_elg") or {}
    itc_avl_in = itc_in.get("itc_avl") or [
        {"ty": "IMPG", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0},
        {"ty": "IMPS", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0},
        {"ty": "ISRC", "iamt": rev_iamt, "camt": rev_camt, "samt": rev_samt, "csamt": 0},
        {"ty": "ISD", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0},
        {
            "ty": "OTH",
            "iamt": data.get("itc_igst", 0),
            "camt": data.get("itc_cgst", 0),
            "samt": data.get("itc_sgst", 0),
            "csamt": data.get("itc_cess", 0),
        },
    ]

    itc_avl: list[dict[str, Any]] = []
    avl_tot = {"iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}
    for row in itc_avl_in:
        ty = str(row.get("ty") or "OTH").upper()
        iamt = _parse_non_negative(row.get("iamt", 0), f"itc_avl.{ty}.iamt", errors)
        camt = _parse_non_negative(row.get("camt", 0), f"itc_avl.{ty}.camt", errors)
        samt = _parse_non_negative(row.get("samt", 0), f"itc_avl.{ty}.samt", errors)
        csamt = _parse_non_negative(row.get("csamt", 0), f"itc_avl.{ty}.csamt", errors)
        itc_avl.append({"ty": ty, "iamt": iamt, "camt": camt, "samt": samt, "csamt": csamt})
        avl_tot["iamt"] = round(avl_tot["iamt"] + iamt, 2)
        avl_tot["camt"] = round(avl_tot["camt"] + camt, 2)
        avl_tot["samt"] = round(avl_tot["samt"] + samt, 2)
        avl_tot["csamt"] = round(avl_tot["csamt"] + csamt, 2)

    itc_rev_in = itc_in.get("itc_rev") or [
        {"ty": "RUL", "iamt": 0, "camt": 0, "samt": 0, "csamt": 0},
        {"ty": "OTH", "iamt": data.get("itc_reversed", 0), "camt": 0, "samt": 0, "csamt": 0},
    ]
    itc_rev: list[dict[str, Any]] = []
    rev_tot = {"iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0}
    for row in itc_rev_in:
        ty = str(row.get("ty") or "OTH").upper()
        iamt = _parse_non_negative(row.get("iamt", 0), f"itc_rev.{ty}.iamt", errors)
        camt = _parse_non_negative(row.get("camt", 0), f"itc_rev.{ty}.camt", errors)
        samt = _parse_non_negative(row.get("samt", 0), f"itc_rev.{ty}.samt", errors)
        csamt = _parse_non_negative(row.get("csamt", 0), f"itc_rev.{ty}.csamt", errors)
        itc_rev.append({"ty": ty, "iamt": iamt, "camt": camt, "samt": samt, "csamt": csamt})
        rev_tot["iamt"] = round(rev_tot["iamt"] + iamt, 2)
        rev_tot["camt"] = round(rev_tot["camt"] + camt, 2)
        rev_tot["samt"] = round(rev_tot["samt"] + samt, 2)
        rev_tot["csamt"] = round(rev_tot["csamt"] + csamt, 2)

    itc_net = {
        "iamt": round(avl_tot["iamt"] - rev_tot["iamt"], 2),
        "camt": round(avl_tot["camt"] - rev_tot["camt"], 2),
        "samt": round(avl_tot["samt"] - rev_tot["samt"], 2),
        "csamt": round(avl_tot["csamt"] - rev_tot["csamt"], 2),
    }
    itc_inelg = itc_in.get("itc_inelg") or [
        {
            "ty": "RUL",
            "iamt": _parse_non_negative(data.get("itc_ineligible_17_5", 0), "itc_ineligible_17_5", errors),
            "camt": 0.0,
            "samt": 0.0,
            "csamt": 0.0,
        },
        {"ty": "OTH", "iamt": 0.0, "camt": 0.0, "samt": 0.0, "csamt": 0.0},
    ]

    intr = data.get("intr_ltfee") or {}
    intr_det = intr.get("intr_details") or {
        "iamt": _parse_non_negative(data.get("interest_igst", 0), "interest_igst", errors),
        "camt": _parse_non_negative(data.get("interest_cgst", 0), "interest_cgst", errors),
        "samt": _parse_non_negative(data.get("interest_sgst", 0), "interest_sgst", errors),
        "csamt": 0.0,
    }
    ltfee_det = intr.get("ltfee_details") or {
        "iamt": 0.0,
        "camt": _parse_non_negative(data.get("late_fee_cgst", 0), "late_fee_cgst", errors),
        "samt": _parse_non_negative(data.get("late_fee_sgst", 0), "late_fee_sgst", errors),
        "csamt": 0.0,
    }

    output_tax = round(osup_iamt + osup_camt + osup_samt + osup_csamt + osup_zero_iamt + rev_iamt + rev_camt + rev_samt, 2)
    itc_available = round(max(0.0, itc_net["iamt"] + itc_net["camt"] + itc_net["samt"] + itc_net["csamt"]), 2)
    net_payable = round(max(0.0, output_tax - itc_available), 2)

    schema_version = "GSTN-GSTR3B-PREP-3.0"
    payload = {
        "gstin": gstin,
        "ret_period": ret_period,
        "sup_details": {
            "osup_det": {
                "txval": osup_txval,
                "iamt": osup_iamt,
                "camt": osup_camt,
                "samt": osup_samt,
                "csamt": osup_csamt,
            },
            "osup_zero": {"txval": osup_zero_txval, "iamt": osup_zero_iamt, "csamt": 0.0},
            "osup_nil_exmp": {"txval": osup_nil},
            "isup_rev": {
                "txval": rev_txval,
                "iamt": rev_iamt,
                "camt": rev_camt,
                "samt": rev_samt,
                "csamt": 0.0,
            },
            "osup_nongst": {"txval": osup_nongst},
        },
        "inter_sup": data.get("inter_sup") or {"unreg_details": [], "comp_details": [], "uin_details": []},
        "itc_elg": {
            "itc_avl": itc_avl,
            "itc_rev": itc_rev,
            "itc_net": itc_net,
            "itc_inelg": itc_inelg,
        },
        "inward_sup": data.get("inward_sup") or {"isup_details": [{"ty": "GST", "inter": 0.0, "intra": 0.0}]},
        "intr_ltfee": {
            "intr_details": intr_det,
            "ltfee_details": ltfee_det,
        },
        "summary": {
            "output_tax": output_tax,
            "itc_available": itc_available,
            "net_payable": net_payable,
        },
        "disclaimer": DISCLAIMER,
    }

    refs = dict(source_refs or {})
    refs.setdefault("ret_period", ret_period)
    refs.setdefault("output_tax", output_tax)
    refs.setdefault("itc_available", itc_available)

    return _make_result(
        export_type="GSTR3B_JSON",
        financial_year=fy,
        tax_period=ret_period,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=payload,
        file_format="json",
    )


# ---------------------------------------------------------------------------
# 5. GSTR9_SUMMARY (Annual GST Return Summary)
# ---------------------------------------------------------------------------

def prepare_gstr9_summary(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    tax_period = (data.get("tax_period") or fy).strip()
    gstin = (data.get("gstin") or c.get("gstin") or "").strip().upper()
    g_check = validate_gstin(gstin)
    if not g_check.get("valid"):
        errors.append(
            {
                "field": "gstin",
                "code": "INVALID_GSTIN",
                "message": f"Invalid taxpayer GSTIN {gstin!r}: {g_check.get('reason')}",
            }
        )

    b2c_taxable = _parse_non_negative(data.get("b2c_taxable", 0), "b2c_taxable", errors)
    b2b_taxable = _parse_non_negative(data.get("b2b_taxable", 0), "b2b_taxable", errors)
    exports_zero = _parse_non_negative(data.get("exports_zero_rated", 0), "exports_zero_rated", errors)
    exempt_nil = _parse_non_negative(data.get("exempt_nil_nongst", 0), "exempt_nil_nongst", errors)
    outward_tax_total = _parse_non_negative(data.get("outward_tax_total", 0), "outward_tax_total", errors)

    itc_3b = _parse_non_negative(data.get("itc_availed_3b", 0), "itc_availed_3b", errors)
    itc_2b = _parse_non_negative(data.get("itc_as_per_2b", 0), "itc_as_per_2b", errors)
    itc_reversed = _parse_non_negative(data.get("itc_reversed", 0), "itc_reversed", errors)
    tax_paid_cash = _parse_non_negative(data.get("tax_paid_cash", 0), "tax_paid_cash", errors)
    tax_paid_itc = _parse_non_negative(data.get("tax_paid_itc", 0), "tax_paid_itc", errors)

    table4_total = round(b2c_taxable + b2b_taxable + exports_zero, 2)
    aggregate_turnover = round(table4_total + exempt_nil, 2)
    net_itc = round(itc_3b - itc_reversed, 2)
    if net_itc < 0:
        errors.append(
            {
                "field": "itc_reversed",
                "code": "ITC_REVERSAL_EXCEEDS_AVAILED",
                "message": f"ITC reversed ({itc_reversed}) exceeds ITC availed in 3B ({itc_3b})",
            }
        )
    itc_diff_2b = round(itc_2b - itc_3b, 2)
    total_tax_paid = round(tax_paid_cash + tax_paid_itc, 2)

    schema_version = "GSTN-GSTR9-PREP-1.0"
    payload = {
        "schema_version": schema_version,
        "gstin": gstin,
        "financial_year": fy,
        "legal_name": (data.get("legal_name") or c.get("name") or "").strip(),
        "table_4_outward_taxable": {
            "4A_b2c": b2c_taxable,
            "4B_b2b": b2b_taxable,
            "4C_exports_zero_rated": exports_zero,
            "4N_total_taxable_turnover": table4_total,
            "total_outward_tax": outward_tax_total,
        },
        "table_5_exempt_nil_nongst": {
            "total_exempt_nil_nongst": exempt_nil,
            "5N_aggregate_turnover": aggregate_turnover,
        },
        "table_6_itc_availed": {
            "6A_itc_as_per_gstr3b": itc_3b,
            "6O_total_itc_availed": itc_3b,
        },
        "table_7_itc_reversed": {
            "7H_total_itc_reversed": itc_reversed,
            "7J_net_itc_available": max(0.0, net_itc),
        },
        "table_8_other_itc_info": {
            "8A_itc_per_gstr2a_2b": itc_2b,
            "8B_8C_itc_availed": itc_3b,
            "8D_difference": itc_diff_2b,
        },
        "table_9_tax_paid": {
            "paid_through_itc": tax_paid_itc,
            "paid_in_cash": tax_paid_cash,
            "total_tax_paid": total_tax_paid,
            "tax_payable_balance": round(max(0.0, outward_tax_total - total_tax_paid), 2),
        },
        "disclaimer": DISCLAIMER,
    }

    refs = dict(source_refs or {})
    refs.setdefault("aggregate_turnover", aggregate_turnover)
    refs.setdefault("net_itc", max(0.0, net_itc))

    return _make_result(
        export_type="GSTR9_SUMMARY",
        financial_year=fy,
        tax_period=tax_period,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=payload,
        file_format="json",
    )


# ---------------------------------------------------------------------------
# 6. GSTR9C_RECON (Books vs GSTR-1 / GSTR-3B / GSTR-9 Reconciliation)
# ---------------------------------------------------------------------------

def prepare_gstr9c_recon(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    tax_period = (data.get("tax_period") or fy).strip()
    gstin = (data.get("gstin") or c.get("gstin") or "").strip().upper()
    g_check = validate_gstin(gstin)
    if not g_check.get("valid"):
        errors.append(
            {
                "field": "gstin",
                "code": "INVALID_GSTIN",
                "message": f"Invalid taxpayer GSTIN {gstin!r}: {g_check.get('reason')}",
            }
        )

    turnover_books = _parse_non_negative(data.get("turnover_per_books", 0), "turnover_per_books", errors)
    turnover_adj = round(_r(data.get("turnover_adjustments", 0)), 2)
    turnover_gstr9 = _parse_non_negative(data.get("turnover_per_gstr9", 0), "turnover_per_gstr9", errors)

    tax_books = _parse_non_negative(data.get("tax_payable_per_books", 0), "tax_payable_per_books", errors)
    tax_gstr9 = _parse_non_negative(data.get("tax_paid_per_gstr9", 0), "tax_paid_per_gstr9", errors)

    itc_books = _parse_non_negative(data.get("itc_per_books", 0), "itc_per_books", errors)
    itc_gstr9 = _parse_non_negative(data.get("itc_claimed_per_gstr9", 0), "itc_claimed_per_gstr9", errors)

    adjusted_books_turnover = round(turnover_books + turnover_adj, 2)
    unreconciled_turnover = round(adjusted_books_turnover - turnover_gstr9, 2)
    unreconciled_tax = round(tax_books - tax_gstr9, 2)
    unreconciled_itc = round(itc_books - itc_gstr9, 2)

    recon_table = [
        {
            "part": "Part II (Table 5 & 7)",
            "description": "Gross / Taxable Turnover Reconciliation (Audited Books vs GSTR-9)",
            "books_amount": adjusted_books_turnover,
            "return_amount": turnover_gstr9,
            "difference": unreconciled_turnover,
            "status": "RECONCILED" if abs(unreconciled_turnover) <= 1.0 else "UNRECONCILED",
        },
        {
            "part": "Part III (Table 9)",
            "description": "Tax Liability & Payment Reconciliation (Books vs GSTR-9/3B)",
            "books_amount": tax_books,
            "return_amount": tax_gstr9,
            "difference": unreconciled_tax,
            "status": "RECONCILED" if abs(unreconciled_tax) <= 1.0 else "UNRECONCILED",
        },
        {
            "part": "Part IV (Table 12 & 14)",
            "description": "Input Tax Credit Reconciliation (Books vs GSTR-9/3B)",
            "books_amount": itc_books,
            "return_amount": itc_gstr9,
            "difference": unreconciled_itc,
            "status": "RECONCILED" if abs(unreconciled_itc) <= 1.0 else "UNRECONCILED",
        },
    ]

    schema_version = "GSTN-GSTR9C-PREP-1.0"
    payload = {
        "schema_version": schema_version,
        "gstin": gstin,
        "financial_year": fy,
        "legal_name": (data.get("legal_name") or c.get("name") or "").strip(),
        "part_ii_turnover_recon": {
            "5A_turnover_per_audited_books": turnover_books,
            "5O_adjustments_net": turnover_adj,
            "5P_adjusted_turnover": adjusted_books_turnover,
            "5Q_turnover_per_gstr9": turnover_gstr9,
            "5R_unreconciled_turnover": unreconciled_turnover,
        },
        "part_iii_tax_recon": {
            "9P_total_tax_payable_books": tax_books,
            "9Q_total_tax_paid_gstr9": tax_gstr9,
            "9R_unreconciled_tax": unreconciled_tax,
        },
        "part_iv_itc_recon": {
            "12A_itc_per_audited_books": itc_books,
            "12D_itc_claimed_gstr9": itc_gstr9,
            "12F_unreconciled_itc": unreconciled_itc,
        },
        "reconciliation_table": recon_table,
        "fully_reconciled": all(row["status"] == "RECONCILED" for row in recon_table),
        "auditor_remarks": (data.get("auditor_remarks") or "").strip(),
        "disclaimer": DISCLAIMER,
    }

    refs = dict(source_refs or {})
    refs.setdefault("unreconciled_turnover", unreconciled_turnover)
    refs.setdefault("unreconciled_tax", unreconciled_tax)
    refs.setdefault("unreconciled_itc", unreconciled_itc)

    return _make_result(
        export_type="GSTR9C_RECON",
        financial_year=fy,
        tax_period=tax_period,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=payload,
        file_format="json",
    )


# ---------------------------------------------------------------------------
# 7. FORM_3CD_WORKPAPER (Tax Audit Clauses 1–44 Working Papers)
# ---------------------------------------------------------------------------

_FORM_3CD_CLAUSE_TITLES: dict[int, str] = {
    1: "Name of the assessee",
    2: "Address of the assessee",
    3: "Permanent Account Number (PAN) / Aadhaar",
    4: "Whether assessee is liable to pay indirect tax (GSTIN/Registration)",
    5: "Status (Individual / HUF / Firm / LLP / Company)",
    6: "Previous Year",
    7: "Assessment Year",
    8: "Relevant clause of section 44AB under which audit has been conducted",
    9: "Details of partners / members and profit-sharing ratio",
    10: "Nature of business or profession",
    11: "Books of account maintained and examined",
    12: "Presumptive income included in Profit & Loss",
    13: "Method of accounting employed & ICDS adjustments",
    14: "Method of valuation of closing stock (ICDS II)",
    15: "Capital asset converted into stock-in-trade",
    16: "Amounts not credited to Profit & Loss account",
    17: "Transfer of land/building below stamp duty value (Sec 43CA/50C)",
    18: "Depreciation allowable u/s 32",
    19: "Amounts admissible u/s 32AC/33AB/35/35D etc.",
    20: "Bonus/commission/PF/ESI received from employees u/s 36(1)(va)",
    21: "Amounts debited to P&L (capital/personal/disallowed u/s 40(a)/40A)",
    22: "Interest inadmissible u/s 23 of MSME Act, 2006",
    23: "Payments made to specified persons u/s 40A(2)(b)",
    24: "Amounts deemed to be profits u/s 32AC/33AB/33AC",
    25: "Amounts chargeable u/s 41",
    26: "Sums referred to in section 43B (taxes, duties, bonus, leave, MSME)",
    27: "CENVAT/GST Input Credit availed/utilized",
    28: "Property received without/inadequate consideration u/s 56(2)(viia)",
    29: "Consideration received for shares exceeding FMV u/s 56(2)(viib)",
    30: "Hundi borrowing/repayment u/s 69D & primary adjustment u/s 92CE",
    31: "Loans/deposits accepted or repaid exceeding Rs. 20,000 (Sec 269SS/269T/269ST)",
    32: "Brought forward loss / unabsorbed depreciation",
    33: "Chapter VI-A / Section 10A/10AA deductions",
    34: "Tax Deduction/Collection at Source (TDS/TCS) compliance",
    35: "Quantitative details of principal items of goods & closing inventory valuation",
    36: "Tax on distributed profits (historical)",
    37: "Cost audit carried out (if applicable)",
    38: "Central Excise / GST special audit carried out (if applicable)",
    39: "Service tax / GST audit u/s 65/66",
    40: "Accounting ratios (Gross Profit, Net Profit, Stock Turnover, Material Consumed)",
    41: "Details of demand raised or refund issued under other tax laws",
    42: "Statement of financial transactions (SFT Form 61/61A/61B)",
    43: "Country-by-country reporting u/s 286",
    44: "Break-up of total expenditure of entities registered or not registered under GST",
}


def prepare_form_3cd_workpaper(
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    c = client or {}

    fy = _validate_fy_field(data.get("financial_year") or c.get("financial_year"), errors)
    tax_period = (data.get("tax_period") or fy).strip()
    try:
        expected_ay = ay_from_fy(fy)
    except ValueError:
        expected_ay = ""
    ay = (data.get("assessment_year") or expected_ay).strip()

    pan = (data.get("pan") or c.get("pan") or "").strip().upper()
    if not validate_pan(pan):
        errors.append(
            {
                "field": "pan",
                "code": "INVALID_PAN",
                "message": f"Valid 10-character PAN is required for Form 3CD Clause 3 (got {pan!r})",
            }
        )

    gstin = (data.get("gstin") or c.get("gstin") or "").strip().upper()
    if gstin:
        g_check = validate_gstin(gstin)
        if not g_check.get("valid"):
            errors.append(
                {
                    "field": "gstin",
                    "code": "INVALID_GSTIN",
                    "message": f"Invalid GSTIN in Clause 4 ({gstin!r}): {g_check.get('reason')}",
                }
            )

    turnover = _parse_non_negative(data.get("turnover", 0), "turnover", errors)
    net_profit = _r(data.get("net_profit", 0))
    closing_inventory_value = _parse_non_negative(
        data.get("closing_inventory_value", 0), "closing_inventory_value", errors
    )
    inadmissible_40a = _parse_non_negative(data.get("inadmissible_40a", 0), "inadmissible_40a", errors)
    sec_43b_disallowed = _parse_non_negative(data.get("sec_43b_disallowed", 0), "sec_43b_disallowed", errors)
    tds_total_deducted = _parse_non_negative(data.get("tds_total_deducted", 0), "tds_total_deducted", errors)
    tds_total_deposited = _parse_non_negative(data.get("tds_total_deposited", 0), "tds_total_deposited", errors)

    c44 = data.get("clause_44") or {}
    c44_total = _parse_non_negative(c44.get("total_expenditure", data.get("total_expenditure", 0)), "clause_44.total_expenditure", errors)
    c44_reg_gst = _parse_non_negative(c44.get("gst_registered_entities", 0), "clause_44.gst_registered_entities", errors)
    c44_comp = _parse_non_negative(c44.get("composition_entities", 0), "clause_44.composition_entities", errors)
    c44_exempt = _parse_non_negative(c44.get("other_registered_exempt", 0), "clause_44.other_registered_exempt", errors)
    c44_unreg = _parse_non_negative(c44.get("unregistered_entities", 0), "clause_44.unregistered_entities", errors)
    c44_sum = round(c44_reg_gst + c44_comp + c44_exempt + c44_unreg, 2)
    if c44_total > 0 and abs(c44_sum - c44_total) > 1.0:
        errors.append(
            {
                "field": "clause_44",
                "code": "CLAUSE_44_TOTAL_MISMATCH",
                "message": (
                    f"Clause 44 expenditure breakup sum ({c44_sum}) does not reconcile with "
                    f"total_expenditure ({c44_total})"
                ),
            }
        )

    assessee_name = (data.get("assessee_name") or c.get("name") or "Assessee").strip()
    address = (data.get("address") or c.get("address") or "Address on record").strip()
    entity_type = (data.get("entity_type") or c.get("entity_type") or "proprietorship").strip()
    clause_44ab = (data.get("section_44ab_clause") or "44AB(a)").strip()

    clause_values: dict[str, Any] = {
        "1": assessee_name,
        "2": address,
        "3": pan,
        "4": {"liable_indirect_tax": bool(gstin), "gstin": gstin or None},
        "5": entity_type,
        "6": f"01-04-{fy[:4]} to 31-03-{int(fy[:4]) + 1}",
        "7": ay,
        "8": clause_44ab,
        "10": (data.get("business_activity") or c.get("business_activity") or "Business / Profession").strip(),
        "11": data.get("books_maintained") or ["Cash Book", "Bank Book", "Journal", "General Ledger"],
        "13": {"method": data.get("accounting_method", "Mercantile"), "icds_impact": _r(data.get("icds_impact", 0))},
        "14": {"valuation_method": data.get("inventory_valuation_method", "Lower of Cost or NRV (ICDS II)")},
        "21": {"inadmissible_expenses_40a": inadmissible_40a},
        "26": {"section_43b_disallowed_or_unpaid": sec_43b_disallowed, "items": data.get("sec_43b_items") or []},
        "34": {
            "tds_applicable": bool(data.get("tds_applicable", c.get("tds_applicable", bool(tds_total_deducted)))),
            "tds_deducted": tds_total_deducted,
            "tds_deposited": tds_total_deposited,
            "short_deposit": round(max(0.0, tds_total_deducted - tds_total_deposited), 2),
        },
        "35": {
            "closing_inventory_value": closing_inventory_value,
            "inventory_source": data.get("inventory_source", "Accounting Ledger 1300 / Books Input"),
            "quantitative_items": data.get("quantitative_items") or [],
        },
        "40": {
            "turnover": turnover,
            "net_profit": net_profit,
            "net_profit_margin_pct": round((net_profit / turnover * 100.0), 2) if turnover > 0 else 0.0,
        },
        "44": {
            "total_expenditure": c44_total,
            "gst_registered_entities": c44_reg_gst,
            "composition_entities": c44_comp,
            "other_registered_exempt": c44_exempt,
            "unregistered_entities": c44_unreg,
            "reconciled": c44_total == 0 or abs(c44_sum - c44_total) <= 1.0,
        },
    }

    clauses = []
    for num in range(1, 45):
        key = str(num)
        clauses.append(
            {
                "clause_number": num,
                "title": _FORM_3CD_CLAUSE_TITLES[num],
                "status": "POPULATED" if key in clause_values else "APPLICABLE_REVIEW_REQUIRED",
                "data": clause_values.get(key, data.get(f"clause_{num}") or {"notes": "Verify applicability"}),
            }
        )

    schema_version = "ITD-FORM3CD-WORKPAPER-PREP-2025.1"
    payload = {
        "schema_version": schema_version,
        "form_name": "Form 3CD Working Papers (Clauses 1-44)",
        "assessee_name": assessee_name,
        "pan": pan,
        "gstin": gstin,
        "financial_year": fy,
        "assessment_year": ay,
        "section_44ab_clause": clause_44ab,
        "clauses_count": 44,
        "clauses": clauses,
        "clause_35_closing_inventory_value": closing_inventory_value,
        "disclaimer": DISCLAIMER,
    }

    refs = dict(source_refs or {})
    refs.setdefault("clauses_count", 44)
    refs.setdefault("closing_inventory_value", closing_inventory_value)
    refs.setdefault("turnover", turnover)

    return _make_result(
        export_type="FORM_3CD_WORKPAPER",
        financial_year=fy,
        tax_period=tax_period,
        schema_version=schema_version,
        errors=errors,
        source_refs=refs,
        payload=payload,
        file_format="json",
    )


# ---------------------------------------------------------------------------
# Unified Dispatcher
# ---------------------------------------------------------------------------

def generate_statutory_export(
    export_type: str,
    data: dict[str, Any],
    *,
    client: Optional[dict[str, Any]] = None,
    source_refs: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    et = (export_type or "").strip().upper()
    if et not in EXPORT_TYPES:
        raise ValueError(f"Unsupported export_type {export_type!r}. Allowed: {', '.join(EXPORT_TYPES)}")

    if et == "ITR_JSON":
        return prepare_itr_json(data, client=client, source_refs=source_refs)
    if et == "TDS_FVU":
        return prepare_tds_fvu(data, client=client, source_refs=source_refs)
    if et == "GSTR1_JSON":
        return prepare_gstr1_json(data, client=client, source_refs=source_refs)
    if et == "GSTR3B_JSON":
        return prepare_gstr3b_json(data, client=client, source_refs=source_refs)
    if et == "GSTR9_SUMMARY":
        return prepare_gstr9_summary(data, client=client, source_refs=source_refs)
    if et == "GSTR9C_RECON":
        return prepare_gstr9c_recon(data, client=client, source_refs=source_refs)
    return prepare_form_3cd_workpaper(data, client=client, source_refs=source_refs)
