"""Tally Prime XML & Standard Accounting Import/Export Parser (Tally Companion).

Supports file-based Tally XML interoperability (not live TallyPrime ODBC/server sync):
1. Ledgers (Masters) with group & keyword mapping to TaxShield Chart of Accounts
2. Vouchers (Daybook / Transactions: Sales, Purchase, Payment, Receipt, Journal, Contra, etc.)
3. Trial Balance summaries & reconciliation against TaxShield books
4. Duplicate detection (intra-XML and cross-import via deterministic voucher hash)
5. Strict XXE & size guards (<= 10 MB, rejects <!DOCTYPE / <!ENTITY before parsing)
6. Strict YYYYMMDD calendar date validation, numeric AMOUNT validation, and structured errors/warnings
7. Export: Serializes TaxShield `accounting.py` (`lines`/`account_code`) AND legacy (`entries`/`ledger_name`)
   journals into Tally-compliant XML with reverse COA-to-Tally-ledger mapping.
"""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

from app.accounting import COA, COA_SEED

MAX_TALLY_XML_BYTES = 10 * 1024 * 1024  # 10 MB safety limit

_XXE_DECL_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)

# Standard mapping of Tally Master Groups to TaxShield Account Categories
TALLY_GROUP_MAP: Dict[str, str] = {
    # Assets
    "current assets": "asset",
    "bank accounts": "asset",
    "cash-in-hand": "asset",
    "sundry debtors": "asset",
    "deposits (asset)": "asset",
    "loans & advances (asset)": "asset",
    "stock-in-hand": "asset",
    "fixed assets": "asset",
    "investments": "asset",
    # Liabilities
    "current liabilities": "liability",
    "sundry creditors": "liability",
    "duties & taxes": "liability",
    "provisions": "liability",
    "bank od a/c": "liability",
    "loans (liability)": "liability",
    "secured loans": "liability",
    "unsecured loans": "liability",
    # Equity
    "capital account": "equity",
    "reserves & surplus": "equity",
    # Income
    "sales accounts": "income",
    "direct incomes": "income",
    "indirect incomes": "income",
    # Expense
    "purchase accounts": "expense",
    "direct expenses": "expense",
    "indirect expenses": "expense",
}

TALLY_GROUP_TO_COA_CODE: Dict[str, str] = {
    "cash-in-hand": "1000",
    "bank accounts": "1010",
    "sundry debtors": "1100",
    "stock-in-hand": "1300",
    "fixed assets": "1400",
    "investments": "1500",
    "deposits (asset)": "1500",
    "loans & advances (asset)": "1500",
    "current assets": "1500",
    "sundry creditors": "2000",
    "duties & taxes": "2100",
    "bank od a/c": "2400",
    "loans (liability)": "2400",
    "secured loans": "2400",
    "unsecured loans": "2400",
    "current liabilities": "2500",
    "provisions": "2500",
    "capital account": "3000",
    "reserves & surplus": "3200",
    "sales accounts": "4000",
    "direct incomes": "4100",
    "indirect incomes": "4200",
    "purchase accounts": "5000",
    "direct expenses": "5900",
    "indirect expenses": "5900",
}

_ACCOUNT_TYPE_DEFAULT_COA: Dict[str, str] = {
    "asset": "1500",
    "liability": "2500",
    "equity": "3000",
    "income": "4200",
    "expense": "5900",
}

TALLY_XML_FORMAT_INFO: Dict[str, Any] = {
    "positioning": "Tally Companion (XML File Exchange & Reconciliation)",
    "live_sync_claimed": False,
    "tested_formats": [
        "Tally Prime / Tally.ERP 9 Masters XML (<ENVELOPE><BODY>...<LEDGER NAME='...'><PARENT>...</PARENT><OPENINGBALANCE>...</OPENINGBALANCE></LEDGER>)",
        "Tally Prime / Tally.ERP 9 Vouchers / Daybook XML (<ENVELOPE><BODY>...<VOUCHER VCHTYPE='...' DATE='YYYYMMDD'><VOUCHERNUMBER>...</VOUCHERNUMBER><ALLLEDGERENTRIES.LIST>...</ALLLEDGERENTRIES.LIST></VOUCHER>)",
        "TaxShield Export XML (<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA>...</IMPORTDATA></BODY></ENVELOPE>)",
    ],
    "supported_voucher_types": [
        "Sales",
        "Purchase",
        "Payment",
        "Receipt",
        "Journal",
        "Contra",
        "Credit Note",
        "Debit Note",
    ],
    "limitations": [
        "File-based XML exchange only; TaxShield does not perform live TallyPrime ODBC, HTTP port 9000, or background database sync.",
        "Supports standard Ledger masters and double-entry accounting vouchers; inventory item allocations, cost-centre breakups, payroll sub-ledgers, and multi-currency rates are not imported into accounting journals.",
        "XML uploads larger than 10 MB or containing <!DOCTYPE / <!ENTITY declarations are rejected for XXE security.",
    ],
}


@dataclass
class TallyImportResult:
    ledgers: List[Dict[str, Any]] = field(default_factory=list)
    vouchers: List[Dict[str, Any]] = field(default_factory=list)
    valid_vouchers: List[Dict[str, Any]] = field(default_factory=list)
    duplicate_vouchers: List[Dict[str, Any]] = field(default_factory=list)
    unbalanced_vouchers: List[Dict[str, Any]] = field(default_factory=list)
    missing_ledgers: List[str] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    trial_balance: Dict[str, Any] = field(default_factory=dict)
    ledger_mappings: Dict[str, str] = field(default_factory=dict)
    voucher_type_mappings: Dict[str, str] = field(default_factory=dict)
    reconciliation_summary: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "ledgers": self.ledgers,
            "vouchers": self.vouchers,
            "valid_vouchers": self.valid_vouchers,
            "duplicate_vouchers": self.duplicate_vouchers,
            "unbalanced_vouchers": self.unbalanced_vouchers,
            "missing_ledgers": self.missing_ledgers,
            "errors": self.errors,
            "warnings": self.warnings,
            "trial_balance": self.trial_balance,
            "ledger_mappings": self.ledger_mappings,
            "voucher_type_mappings": self.voucher_type_mappings,
            "reconciliation_summary": self.reconciliation_summary,
        }


def map_tally_group(parent_group: str) -> str:
    """Map a Tally group name to TaxShield's 5 core types: asset, liability, equity, income, expense."""
    cleaned = (parent_group or "").strip().lower()
    if cleaned in TALLY_GROUP_MAP:
        return TALLY_GROUP_MAP[cleaned]
    if "income" in cleaned or "sales" in cleaned or "revenue" in cleaned:
        return "income"
    if "expense" in cleaned or "purchase" in cleaned:
        return "expense"
    if "liability" in cleaned or "liabilities" in cleaned or "creditor" in cleaned or "loan" in cleaned or "tax" in cleaned:
        return "liability"
    if "capital" in cleaned or "reserve" in cleaned or "equity" in cleaned:
        return "equity"
    return "asset"


def suggest_coa_code(ledger_name: str, parent_group: str = "") -> str:
    """Deterministically suggest a TaxShield COA account code for a Tally ledger."""
    name_l = (ledger_name or "").strip().lower()
    parent_l = (parent_group or "").strip().lower()

    # Specific name hints for granular expense/tax/cash accounts
    if "cash" in name_l and "bank" not in name_l:
        return "1000"
    if "upi" in name_l:
        return "1020"
    if "bank" in name_l and "od" not in parent_l and "loan" not in parent_l:
        return "1010"
    if "tds" in name_l and ("receivable" in name_l or "asset" in parent_l):
        return "1210"
    if "tds" in name_l:
        return "2200"
    if "gst" in name_l or "igst" in name_l or "cgst" in name_l or "sgst" in name_l:
        if "input" in name_l or "credit" in name_l or "receivable" in name_l:
            return "1200"
        if "payable" in name_l and "net" in name_l:
            return "2110"
        return "2100"
    if "rent" in name_l:
        return "5100"
    if "salar" in name_l or "wages" in name_l or "payroll" in name_l:
        return "5200"
    if "utilit" in name_l or "electric" in name_l or "water" in name_l or "internet" in name_l:
        return "5300"
    if "travel" in name_l or "conveyance" in name_l:
        return "5400"
    if "office" in name_l or "stationery" in name_l:
        return "5500"
    if "insurance" in name_l:
        return "5600"
    if "interest" in name_l and ("loan" in name_l or "expense" in parent_l or not parent_l):
        return "5700"
    if "depreciation" in name_l:
        return "5800"
    if "consult" in name_l or "service" in name_l or "professional fee" in name_l:
        if "income" in parent_l or "sales" in parent_l:
            return "4100"

    if parent_l in TALLY_GROUP_TO_COA_CODE:
        return TALLY_GROUP_TO_COA_CODE[parent_l]

    acct_type = map_tally_group(parent_group)
    return _ACCOUNT_TYPE_DEFAULT_COA.get(acct_type, "5900")


def parse_tally_date(date_str: str) -> str:
    """Strictly parse Tally YYYYMMDD date format into ISO YYYY-MM-DD.

    Raises ValueError on non-8-digit strings or invalid calendar dates (e.g. 20240230).
    """
    cleaned = (date_str or "").strip()
    if len(cleaned) != 8 or not cleaned.isdigit():
        raise ValueError(f"Invalid Tally date '{date_str}': expected strict YYYYMMDD format")
    try:
        dt = datetime.strptime(cleaned, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(f"Invalid Tally calendar date '{date_str}': {exc}") from exc
    return dt.strftime("%Y-%m-%d")


def _local_tag(tag: str) -> str:
    return (tag or "").split("}")[-1].upper()


def validate_safe_tally_xml(xml_content: str) -> ET.Element:
    """Validate XML size, reject DOCTYPE/ENTITY (XXE), parse safely, and check ENVELOPE root."""
    if not isinstance(xml_content, str) or not xml_content.strip():
        raise ValueError("XML_EMPTY: XML content cannot be empty")

    size_bytes = len(xml_content.encode("utf-8"))
    if size_bytes > MAX_TALLY_XML_BYTES:
        raise ValueError(
            f"XML_TOO_LARGE: Tally XML exceeds 10 MB limit ({size_bytes} bytes > {MAX_TALLY_XML_BYTES} bytes)"
        )

    if _XXE_DECL_RE.search(xml_content):
        raise ValueError(
            "UNSAFE_XML_XXE: XML contains forbidden <!DOCTYPE or <!ENTITY declaration (XXE protection)"
        )

    try:
        root = ET.fromstring(xml_content)
    except ET.ParseError as exc:
        raise ValueError(f"MALFORMED_XML: Failed to parse XML: {exc}") from exc

    if _local_tag(root.tag) != "ENVELOPE":
        raise ValueError(
            f"UNSUPPORTED_XML_STRUCTURE: Unsupported XML root <{root.tag}>; expected Tally <ENVELOPE>"
        )
    return root


def _compute_voucher_hash(voucher_type: str, voucher_number: str, date_iso: str, total_debit: float, total_credit: float) -> str:
    canonical = f"{voucher_type.strip().lower()}|{voucher_number.strip().lower()}|{date_iso}|{total_debit:.2f}|{total_credit:.2f}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _extract_ledgers_from_root(root: ET.Element) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    ledgers: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for ledger_node in root.iter("LEDGER"):
        name = (ledger_node.get("NAME") or "").strip()
        if not name:
            name_elem = ledger_node.find("NAME")
            if name_elem is not None and name_elem.text:
                name = name_elem.text.strip()
        if not name:
            errors.append({
                "code": "MISSING_LEDGER_NAME",
                "message": "Encountered <LEDGER> node with empty NAME attribute/element",
                "field": "NAME",
            })
            continue

        parent_node = ledger_node.find("PARENT")
        parent = parent_node.text.strip() if parent_node is not None and parent_node.text else "General"

        op_node = ledger_node.find("OPENINGBALANCE")
        op_raw = op_node.text.strip() if op_node is not None and op_node.text else "0"
        try:
            op_val = float(op_raw)
        except ValueError:
            errors.append({
                "code": "INVALID_AMOUNT",
                "message": f"Ledger '{name}' has non-numeric OPENINGBALANCE '{op_raw}'",
                "ledger_name": name,
                "field": "OPENINGBALANCE",
            })
            warnings.append(f"Ledger '{name}' has invalid OPENINGBALANCE '{op_raw}'")
            op_val = 0.0

        coa_code = suggest_coa_code(name, parent)
        ledgers.append({
            "name": name,
            "tally_parent": parent,
            "account_type": map_tally_group(parent),
            "opening_balance": round(abs(op_val), 2),
            "balance_type": "credit" if op_val < 0 else "debit",
            "suggested_coa_code": coa_code,
            "suggested_coa_name": COA.get(coa_code, {}).get("name", name),
        })

    return ledgers, errors, warnings


def parse_tally_xml_masters(xml_content: str) -> List[Dict[str, Any]]:
    """Parse Tally XML Masters for Ledgers.

    Extracts name, parent group, opening balance, and TaxShield category.
    """
    root = validate_safe_tally_xml(xml_content)
    ledgers, _, _ = _extract_ledgers_from_root(root)
    return ledgers


def _extract_vouchers_from_root(
    root: ET.Element,
    *,
    known_ledgers: Optional[Set[str]] = None,
    ledger_mappings: Optional[Dict[str, str]] = None,
    voucher_type_mappings: Optional[Dict[str, str]] = None,
    existing_voucher_hashes: Optional[Set[str]] = None,
    existing_voucher_keys: Optional[Set[Tuple[str, str, str]]] = None,
    strict_ledgers: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str], List[str]]:
    vouchers: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    missing_ledgers_set: Set[str] = set()

    seen_dedup_keys: Set[str] = set()
    seen_hashes: Set[str] = set(existing_voucher_hashes or set())
    seen_triplets: Set[Tuple[str, str, str]] = set(existing_voucher_keys or set())

    ledger_mappings = ledger_mappings or {}
    voucher_type_mappings = voucher_type_mappings or {}
    known_lower = {k.strip().lower() for k in (known_ledgers or set())}
    mapped_lower = {k.strip().lower() for k in ledger_mappings.keys()}

    for idx, vch in enumerate(root.iter("VOUCHER"), start=1):
        vch_type = (vch.get("VCHTYPE") or "").strip()
        if not vch_type:
            t_node = vch.find("VOUCHERTYPENAME")
            if t_node is not None and t_node.text:
                vch_type = t_node.text.strip()

        vch_num_node = vch.find("VOUCHERNUMBER")
        vch_num = vch_num_node.text.strip() if vch_num_node is not None and vch_num_node.text else (vch.get("VOUCHERNUMBER") or "").strip()
        vch_label = vch_num or f"#{idx}"

        date_node = vch.find("DATE")
        date_raw = (date_node.text.strip() if date_node is not None and date_node.text else "") or (vch.get("DATE") or "").strip()

        narr_node = vch.find("NARRATION")
        narration = narr_node.text.strip() if narr_node is not None and narr_node.text else ""

        vch_errors: List[Dict[str, Any]] = []

        if not vch_type:
            err = {
                "code": "MISSING_VOUCHER_TYPE",
                "message": f"Voucher {vch_label} is missing VCHTYPE / VOUCHERTYPENAME",
                "voucher_number": vch_num,
                "field": "VOUCHERTYPENAME",
            }
            vch_errors.append(err)
            errors.append(err)
            warnings.append(err["message"])

        date_str = ""
        if not date_raw:
            err = {
                "code": "MISSING_DATE",
                "message": f"Voucher {vch_label} is missing DATE",
                "voucher_number": vch_num,
                "field": "DATE",
            }
            vch_errors.append(err)
            errors.append(err)
            warnings.append(err["message"])
        else:
            try:
                date_str = parse_tally_date(date_raw)
            except ValueError as exc:
                err = {
                    "code": "INVALID_DATE",
                    "message": f"Voucher {vch_label}: {exc}",
                    "voucher_number": vch_num,
                    "field": "DATE",
                }
                vch_errors.append(err)
                errors.append(err)
                warnings.append(err["message"])
                date_str = date_raw

        entries: List[Dict[str, Any]] = []
        debit_total = 0.0
        credit_total = 0.0

        for leg in vch.iter():
            if leg.tag in ("ALLLEDGERENTRIES.LIST", "LEDGERENTRIES.LIST"):
                l_name_node = leg.find("LEDGERNAME")
                amt_node = leg.find("AMOUNT")
                l_name = l_name_node.text.strip() if l_name_node is not None and l_name_node.text else ""
                amt_raw = amt_node.text.strip() if amt_node is not None and amt_node.text else ""

                if not l_name:
                    err = {
                        "code": "MISSING_LEDGER",
                        "message": f"Voucher {vch_label} has an entry with missing LEDGERNAME",
                        "voucher_number": vch_num,
                        "field": "LEDGERNAME",
                    }
                    vch_errors.append(err)
                    errors.append(err)
                    warnings.append(err["message"])
                    continue

                if not amt_raw:
                    err = {
                        "code": "INVALID_AMOUNT",
                        "message": f"Voucher {vch_label}, ledger '{l_name}': missing AMOUNT",
                        "voucher_number": vch_num,
                        "ledger_name": l_name,
                        "field": "AMOUNT",
                    }
                    vch_errors.append(err)
                    errors.append(err)
                    warnings.append(err["message"])
                    continue

                try:
                    amt = float(amt_raw)
                except ValueError:
                    err = {
                        "code": "INVALID_AMOUNT",
                        "message": f"Voucher {vch_label}, ledger '{l_name}': non-numeric AMOUNT '{amt_raw}'",
                        "voucher_number": vch_num,
                        "ledger_name": l_name,
                        "field": "AMOUNT",
                    }
                    vch_errors.append(err)
                    errors.append(err)
                    warnings.append(err["message"])
                    continue

                # Check ledger existence if known_ledgers provided
                l_lower = l_name.lower()
                if known_ledgers is not None and l_lower not in known_lower and l_lower not in mapped_lower:
                    missing_ledgers_set.add(l_name)
                    msg = f"Voucher {vch_label}: Ledger '{l_name}' not found in Tally masters or Chart of Accounts"
                    if strict_ledgers:
                        err = {
                            "code": "MISSING_LEDGER",
                            "message": msg,
                            "voucher_number": vch_num,
                            "ledger_name": l_name,
                            "field": "LEDGERNAME",
                        }
                        vch_errors.append(err)
                        errors.append(err)
                    warnings.append(msg)

                # In Tally XML, negative amounts represent Credits, positive are Debits
                if amt < 0:
                    cr = round(abs(amt), 2)
                    dr = 0.0
                    credit_total = round(credit_total + cr, 2)
                else:
                    dr = round(abs(amt), 2)
                    cr = 0.0
                    debit_total = round(debit_total + dr, 2)

                entries.append({
                    "ledger_name": l_name,
                    "debit": dr,
                    "credit": cr,
                })

        if not entries:
            err = {
                "code": "EMPTY_VOUCHER_ENTRIES",
                "message": f"Voucher {vch_label} contains no valid ledger entries",
                "voucher_number": vch_num,
                "field": "ALLLEDGERENTRIES.LIST",
            }
            vch_errors.append(err)
            errors.append(err)
            warnings.append(err["message"])
            continue

        # Double-entry balance check: within 1 paisa (0.01) tolerance
        diff = abs(debit_total - credit_total)
        is_balanced = diff < 0.01
        if not is_balanced:
            err = {
                "code": "UNBALANCED_VOUCHER",
                "message": f"Voucher #{vch_num} on {date_str} is unbalanced: Dr ₹{debit_total:,.2f} != Cr ₹{credit_total:,.2f}",
                "voucher_number": vch_num,
                "field": "AMOUNT",
            }
            vch_errors.append(err)
            errors.append(err)
            warnings.append(err["message"])

        mapped_vch_type = voucher_type_mappings.get(vch_type, vch_type or "Journal")
        vch_hash = _compute_voucher_hash(mapped_vch_type, vch_num, date_str, debit_total, credit_total)
        dedup_key = f"{date_str}:{vch_num}:{round(max(debit_total, credit_total), 2)}"
        triplet = (mapped_vch_type.lower(), vch_num.lower(), date_str)

        is_duplicate = (
            dedup_key in seen_dedup_keys
            or vch_hash in seen_hashes
            or (bool(vch_num) and triplet in seen_triplets)
        )
        if is_duplicate:
            warnings.append(
                f"Duplicate voucher detected: #{vch_num} ({mapped_vch_type}) on {date_str} for ₹{debit_total:,.2f}"
            )
        else:
            seen_dedup_keys.add(dedup_key)
            seen_hashes.add(vch_hash)
            if vch_num:
                seen_triplets.add(triplet)

        vouchers.append({
            "voucher_type": mapped_vch_type,
            "original_voucher_type": vch_type or "Journal",
            "voucher_number": vch_num,
            "date": date_str,
            "narration": narration,
            "entries": entries,
            "total_debit": round(debit_total, 2),
            "total_credit": round(credit_total, 2),
            "is_balanced": is_balanced,
            "is_duplicate": is_duplicate,
            "voucher_hash": vch_hash,
            "has_errors": len(vch_errors) > 0,
            "errors": vch_errors,
        })

    return vouchers, errors, warnings, sorted(missing_ledgers_set)


def parse_tally_xml_vouchers(xml_content: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Parse Tally XML Vouchers (Daybook entries).

    Extracts voucher number, date, type, narration, and entries.
    Validates double-entry equality and flags duplicates.
    Returns:
      (vouchers, warnings)
    """
    root = validate_safe_tally_xml(xml_content)
    vouchers, _, warnings, _ = _extract_vouchers_from_root(root)
    return vouchers, warnings


def parse_tally_trial_balance(xml_content: str) -> Dict[str, Any]:
    """Parse and verify Trial Balance from Tally XML Masters."""
    ledgers = parse_tally_xml_masters(xml_content)
    total_debits = sum(l["opening_balance"] for l in ledgers if l["balance_type"] == "debit")
    total_credits = sum(l["opening_balance"] for l in ledgers if l["balance_type"] == "credit")

    balanced = abs(total_debits - total_credits) < 0.01
    return {
        "ledgers_count": len(ledgers),
        "total_debit": round(total_debits, 2),
        "total_credit": round(total_credits, 2),
        "difference": round(abs(total_debits - total_credits), 2),
        "is_balanced": balanced,
        "ledgers": ledgers,
    }


def parse_tally_xml(
    xml_content: str,
    *,
    ledger_mappings: Optional[Dict[str, str]] = None,
    voucher_type_mappings: Optional[Dict[str, str]] = None,
    existing_accounts: Optional[List[Dict[str, Any]]] = None,
    existing_voucher_hashes: Optional[Set[str]] = None,
    existing_voucher_keys: Optional[Set[Tuple[str, str, str]]] = None,
    strict_ledgers: bool = False,
) -> TallyImportResult:
    """Comprehensive Tally XML parser returning structured TallyImportResult."""
    result = TallyImportResult(
        ledger_mappings=dict(ledger_mappings or {}),
        voucher_type_mappings=dict(voucher_type_mappings or {}),
    )
    try:
        root = validate_safe_tally_xml(xml_content)
    except ValueError as exc:
        msg = str(exc)
        code = "MALFORMED_XML"
        if ":" in msg:
            prefix, rest = msg.split(":", 1)
            if prefix in {"XML_EMPTY", "XML_TOO_LARGE", "UNSAFE_XML_XXE", "MALFORMED_XML", "UNSUPPORTED_XML_STRUCTURE"}:
                code = prefix
                msg = rest.strip()
        result.errors.append({"code": code, "message": msg})
        result.warnings.append(msg)
        return result

    has_ledger_nodes = any(True for _ in root.iter("LEDGER"))
    has_voucher_nodes = any(True for _ in root.iter("VOUCHER"))
    if not has_ledger_nodes and not has_voucher_nodes:
        msg = "Unsupported XML structure: <ENVELOPE> contains no Tally <LEDGER> or <VOUCHER> nodes"
        result.errors.append({"code": "UNSUPPORTED_XML_STRUCTURE", "message": msg})
        result.warnings.append(msg)
        return result

    ledgers, l_errors, l_warnings = _extract_ledgers_from_root(root)
    result.ledgers = ledgers
    result.errors.extend(l_errors)
    result.warnings.extend(l_warnings)

    # Build known ledger set from XML masters + existing accounts
    known_ledgers: Set[str] = {l["name"] for l in ledgers}
    existing_by_name: Dict[str, str] = {}
    for acc in (existing_accounts or []):
        if acc.get("name") and acc.get("code"):
            known_ledgers.add(acc["name"])
            existing_by_name[acc["name"].strip().lower()] = acc["code"]
        for tl in acc.get("tally_ledgers", []) or []:
            known_ledgers.add(tl)
            existing_by_name[tl.strip().lower()] = acc["code"]

    # Determine effective ledger_mappings (explicit overrides -> XML master suggested -> existing COA)
    effective_mappings: Dict[str, str] = {}
    ledger_meta_by_name: Dict[str, Dict[str, Any]] = {}
    for l in ledgers:
        ledger_meta_by_name[l["name"].strip().lower()] = l
        effective_mappings[l["name"]] = (
            result.ledger_mappings.get(l["name"])
            or existing_by_name.get(l["name"].strip().lower())
            or l["suggested_coa_code"]
        )
    for k, v in result.ledger_mappings.items():
        effective_mappings[k] = v

    # When XML has ONLY vouchers and NO <LEDGER> masters, check against existing_accounts if provided,
    # otherwise track missing ledger references if strict_ledgers=True or existing_accounts provided.
    check_known: Optional[Set[str]] = known_ledgers if (has_ledger_nodes or existing_accounts is not None or strict_ledgers) else None

    vouchers, v_errors, v_warnings, missing_ledgers = _extract_vouchers_from_root(
        root,
        known_ledgers=check_known,
        ledger_mappings=effective_mappings,
        voucher_type_mappings=result.voucher_type_mappings,
        existing_voucher_hashes=existing_voucher_hashes,
        existing_voucher_keys=existing_voucher_keys,
        strict_ledgers=strict_ledgers,
    )

    # Enrich voucher entries with mapped COA account_code & account_name -> `lines`
    for v in vouchers:
        lines: List[Dict[str, Any]] = []
        for entry in v["entries"]:
            lname = entry["ledger_name"]
            l_lower = lname.strip().lower()
            if lname in effective_mappings:
                code = effective_mappings[lname]
            elif l_lower in existing_by_name:
                code = existing_by_name[l_lower]
            else:
                meta = ledger_meta_by_name.get(l_lower, {})
                code = suggest_coa_code(lname, meta.get("tally_parent", ""))
                effective_mappings[lname] = code

            coa_name = COA.get(code, {}).get("name", lname)
            lines.append({
                "account_code": code,
                "account_name": coa_name,
                "ledger_name": lname,
                "debit": entry["debit"],
                "credit": entry["credit"],
            })
        v["lines"] = lines

    result.ledger_mappings = effective_mappings
    result.vouchers = vouchers
    result.errors.extend(v_errors)
    result.warnings.extend(v_warnings)
    result.missing_ledgers = missing_ledgers

    result.duplicate_vouchers = [v for v in vouchers if v["is_duplicate"]]
    result.unbalanced_vouchers = [v for v in vouchers if not v["is_balanced"]]
    result.valid_vouchers = [
        v for v in vouchers
        if v["is_balanced"] and not v["is_duplicate"] and not v.get("has_errors")
    ]

    # Trial balance summary across masters (opening) + valid vouchers (activity)
    op_dr = round(sum(l["opening_balance"] for l in ledgers if l["balance_type"] == "debit"), 2)
    op_cr = round(sum(l["opening_balance"] for l in ledgers if l["balance_type"] == "credit"), 2)
    vch_dr = round(sum(v["total_debit"] for v in result.valid_vouchers), 2)
    vch_cr = round(sum(v["total_credit"] for v in result.valid_vouchers), 2)
    result.trial_balance = {
        "ledgers_count": len(ledgers),
        "opening_debit": op_dr,
        "opening_credit": op_cr,
        "opening_balanced": abs(op_dr - op_cr) < 0.01,
        "vouchers_debit": vch_dr,
        "vouchers_credit": vch_cr,
        "vouchers_balanced": abs(vch_dr - vch_cr) < 0.01,
    }
    result.reconciliation_summary = {
        "xml_ledgers_count": len(ledgers),
        "xml_vouchers_count": len(vouchers),
        "valid_vouchers_count": len(result.valid_vouchers),
        "duplicate_vouchers_count": len(result.duplicate_vouchers),
        "unbalanced_vouchers_count": len(result.unbalanced_vouchers),
        "xml_total_debit": vch_dr,
        "xml_total_credit": vch_cr,
    }
    return result


def import_tally_xml(
    xml_content: str,
    *,
    client_id: str = "",
    ledger_mappings: Optional[Dict[str, str]] = None,
    voucher_type_mappings: Optional[Dict[str, str]] = None,
    existing_accounts: Optional[List[Dict[str, Any]]] = None,
    existing_journals: Optional[List[Dict[str, Any]]] = None,
    strict_ledgers: bool = False,
) -> Dict[str, Any]:
    """Pure/deterministic Tally XML import planner producing mapped accounts & journals."""
    existing_hashes: Set[str] = set()
    existing_triplets: Set[Tuple[str, str, str]] = set()
    for j in (existing_journals or []):
        if j.get("status", "posted") != "posted":
            continue
        if j.get("tally_voucher_hash"):
            existing_hashes.add(str(j["tally_voucher_hash"]))
        vnum = str(j.get("voucher_number") or "").strip().lower()
        vtype = str(j.get("voucher_type") or "Journal").strip().lower()
        raw_d = j.get("date_iso") or j.get("date") or ""
        if isinstance(raw_d, datetime):
            d_iso = raw_d.strftime("%Y-%m-%d")
        else:
            d_iso = str(raw_d)[:10]
        if vnum and d_iso:
            existing_triplets.add((vtype, vnum, d_iso))

    res = parse_tally_xml(
        xml_content,
        ledger_mappings=ledger_mappings,
        voucher_type_mappings=voucher_type_mappings,
        existing_accounts=existing_accounts,
        existing_voucher_hashes=existing_hashes,
        existing_voucher_keys=existing_triplets,
        strict_ledgers=strict_ledgers,
    )

    accounts_to_upsert: List[Dict[str, Any]] = []
    seen_codes: Dict[str, Dict[str, Any]] = {}
    for l in res.ledgers:
        code = res.ledger_mappings.get(l["name"], l["suggested_coa_code"])
        coa_meta = COA.get(code)
        acct_type = coa_meta["type"] if coa_meta else l["account_type"]
        acct_name = coa_meta["name"] if coa_meta else l["name"]
        if code not in seen_codes:
            seen_codes[code] = {
                "code": code,
                "name": acct_name,
                "type": acct_type,
                "cashflow": coa_meta.get("cashflow", "operating") if coa_meta else "operating",
                "tally_ledgers": [l["name"]],
                "tally_parent": l["tally_parent"],
            }
            accounts_to_upsert.append(seen_codes[code])
        elif l["name"] not in seen_codes[code]["tally_ledgers"]:
            seen_codes[code]["tally_ledgers"].append(l["name"])

    # Also ensure any voucher ledger mapped to a code is represented in accounts_to_upsert
    for v in res.valid_vouchers:
        for ln in v.get("lines", []):
            code = ln["account_code"]
            lname = ln.get("ledger_name", ln["account_name"])
            if code not in seen_codes:
                coa_meta = COA.get(code)
                seen_codes[code] = {
                    "code": code,
                    "name": coa_meta["name"] if coa_meta else lname,
                    "type": coa_meta["type"] if coa_meta else map_tally_group(""),
                    "cashflow": coa_meta.get("cashflow", "operating") if coa_meta else "operating",
                    "tally_ledgers": [lname],
                    "tally_parent": "General",
                }
                accounts_to_upsert.append(seen_codes[code])
            elif lname not in seen_codes[code]["tally_ledgers"]:
                seen_codes[code]["tally_ledgers"].append(lname)

    journals_to_insert: List[Dict[str, Any]] = []
    for v in res.valid_vouchers:
        journals_to_insert.append({
            "client_id": client_id,
            "voucher_type": v["voucher_type"],
            "original_voucher_type": v["original_voucher_type"],
            "voucher_number": v["voucher_number"],
            "tally_voucher_hash": v["voucher_hash"],
            "date": v["date"],
            "narration": v["narration"],
            "lines": v["lines"],
            "entries": v["entries"],
            "amount": v["total_debit"],
            "status": "posted",
            "source_system": "tally_xml_import",
        })

    return {
        "result": res,
        "accounts_to_upsert": accounts_to_upsert,
        "journals_to_insert": journals_to_insert,
    }


def reconcile_tally_vs_books(
    tally_vouchers: List[Dict[str, Any]],
    trial_balance_report: Dict[str, Any],
    *,
    journals_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Compare Tally XML voucher totals against TaxShield accounting Trial Balance totals."""
    xml_dr = round(sum(float(v.get("total_debit", 0) or 0) for v in tally_vouchers), 2)
    xml_cr = round(sum(float(v.get("total_credit", 0) or 0) for v in tally_vouchers), 2)
    tb_dr = round(float(trial_balance_report.get("total_debit", 0) or 0), 2)
    tb_cr = round(float(trial_balance_report.get("total_credit", 0) or 0), 2)
    diff_dr = round(tb_dr - xml_dr, 2)
    diff_cr = round(tb_cr - xml_cr, 2)

    return {
        "tally_vouchers_count": len(tally_vouchers),
        "tally_total_debit": xml_dr,
        "tally_total_credit": xml_cr,
        "books_journals_count": journals_count,
        "books_total_debit": tb_dr,
        "books_total_credit": tb_cr,
        "books_balanced": bool(trial_balance_report.get("balanced", tb_dr == tb_cr)),
        "difference_debit": diff_dr,
        "difference_credit": diff_cr,
        "reconciled": abs(diff_dr) < 0.01 and abs(diff_cr) < 0.01 and bool(trial_balance_report.get("balanced", True)),
    }


def export_to_tally_xml(
    journals: List[Dict[str, Any]],
    company_name: str = "TaxShield Client",
    *,
    reverse_ledger_mappings: Optional[Dict[str, str]] = None,
    accounts: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Export TaxShield journal entries (and optional Ledger masters) into Tally-compliant XML.

    Supports both `accounting.py` (`lines` with `account_code`/`account_name`) and
    legacy (`entries` with `ledger_name`) schemas.
    """
    reverse_map = dict(reverse_ledger_mappings or {})
    acct_name_by_code: Dict[str, str] = {}
    for acc in (accounts or []):
        code = acc.get("code")
        if code:
            acct_name_by_code[code] = acc.get("name") or code
            if code not in reverse_map and acc.get("tally_ledgers"):
                reverse_map[code] = acc["tally_ledgers"][0]

    root = ET.Element("ENVELOPE")

    header = ET.SubElement(root, "HEADER")
    tally_request = ET.SubElement(header, "TALLYREQUEST")
    tally_request.text = "Import Data"

    body = ET.SubElement(root, "BODY")
    import_data = ET.SubElement(body, "IMPORTDATA")

    req_desc = ET.SubElement(import_data, "REQUESTDESC")
    report_name = ET.SubElement(req_desc, "REPORTNAME")
    report_name.text = "All Masters" if accounts else "Vouchers"
    static_vars = ET.SubElement(req_desc, "STATICVARIABLES")
    svc_company = ET.SubElement(static_vars, "SVCURRENTCOMPANY")
    svc_company.text = company_name or "TaxShield Client"

    req_data = ET.SubElement(import_data, "REQUESTDATA")

    # Optional Ledger Masters
    type_to_tally_parent = {
        "asset": "Current Assets",
        "liability": "Current Liabilities",
        "equity": "Capital Account",
        "income": "Direct Incomes",
        "expense": "Indirect Expenses",
    }
    for acc in (accounts or []):
        code = acc.get("code", "")
        msg = ET.SubElement(req_data, "TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"})
        lname = reverse_map.get(code) or acc.get("name") or code
        ledger_el = ET.SubElement(msg, "LEDGER", {"NAME": lname, "ACTION": "Create"})
        parent_el = ET.SubElement(ledger_el, "PARENT")
        parent_el.text = acc.get("tally_parent") or type_to_tally_parent.get(acc.get("type", ""), "Indirect Expenses")
        op_el = ET.SubElement(ledger_el, "OPENINGBALANCE")
        op_el.text = "0.00"

    for idx, j in enumerate(journals, start=1):
        if j.get("status", "posted") != "posted":
            continue
        msg = ET.SubElement(req_data, "TALLYMESSAGE", {"xmlns:UDF": "TallyUDF"})
        vch_type_str = j.get("voucher_type", "Journal")
        vch = ET.SubElement(msg, "VOUCHER", {"VCHTYPE": vch_type_str, "ACTION": "Create"})

        raw_date = j.get("date_iso") or j.get("date") or ""
        if isinstance(raw_date, datetime):
            date_raw = raw_date.strftime("%Y%m%d")
        else:
            date_raw = str(raw_date)[:10].replace("-", "")

        v_date = ET.SubElement(vch, "DATE")
        v_date.text = date_raw

        v_num = ET.SubElement(vch, "VOUCHERNUMBER")
        v_num.text = str(j.get("voucher_number") or j.get("number") or j.get("id") or j.get("_id") or idx)

        v_type = ET.SubElement(vch, "VOUCHERTYPENAME")
        v_type.text = vch_type_str

        v_narr = ET.SubElement(vch, "NARRATION")
        v_narr.text = j.get("narration", "")

        raw_lines = j.get("lines") or j.get("entries") or []
        for entry in raw_lines:
            leg = ET.SubElement(vch, "ALLLEDGERENTRIES.LIST")

            acc_code = entry.get("account_code") or ""
            resolved_name = (
                reverse_map.get(acc_code)
                or entry.get("ledger_name")
                or entry.get("account_name")
                or acct_name_by_code.get(acc_code)
                or COA.get(acc_code, {}).get("name")
                or acc_code
                or "General"
            )
            lname = ET.SubElement(leg, "LEDGERNAME")
            lname.text = resolved_name

            amt = ET.SubElement(leg, "AMOUNT")
            # In Tally: Debit is positive, Credit is negative
            dr = float(entry.get("debit", 0.0) or 0.0)
            cr = float(entry.get("credit", 0.0) or 0.0)
            if cr > 0:
                amt.text = f"-{cr:.2f}"
            else:
                amt.text = f"{dr:.2f}"

    return ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8")


def get_coa_options() -> List[Dict[str, str]]:
    """Return standard TaxShield Chart of Accounts options for UI mapping selectors."""
    return [
        {"code": c, "name": n, "type": t}
        for c, n, t, _ in COA_SEED
    ]
