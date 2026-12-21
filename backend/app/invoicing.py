"""Phase 5 & Phase 1 Consolidation — Unified two-mode invoicing engine.

Supports two strictly separated modes:
- `client_business`: Client business sales/purchases/credit/debit notes (`db.invoices`,
  prefixes `INV`/`CN`/`DN`, posts to client COA accounts 1100/4000/2100/1200/2000/5000).
- `practice_fee`: CA practice fee billing (`db.practice_invoices`, prefix `PI`,
  SAC `9982` Accounting/Auditing/Bookkeeping services, posts to `db.practice_receipts`,
  NEVER touches client COA/books).
"""
from datetime import datetime, timezone
from typing import Literal, Optional

InvoiceMode = Literal["client_business", "practice_fee"]

PRACTICE_SAC_CODE = "9982"

VALID_TRANSITIONS = {
    "draft": {"sent", "cancelled"},
    "sent": {"viewed", "paid", "partially_paid", "overdue", "cancelled"},
    "viewed": {"paid", "partially_paid", "overdue", "cancelled"},
    "partially_paid": {"paid", "overdue"},
    "overdue": {"paid", "partially_paid"},
    "paid": set(),
    "cancelled": set(),
}

PRACTICE_VALID_TRANSITIONS = {
    "DRAFT": {"ISSUED", "CANCELLED"},
    "ISSUED": {"PARTIAL", "PAID", "OVERDUE", "CANCELLED"},
    "PARTIAL": {"PAID", "OVERDUE", "CANCELLED"},
    "OVERDUE": {"PARTIAL", "PAID", "CANCELLED"},
    "PAID": set(),
    "CANCELLED": set(),
}


def _r(x) -> float:
    return round(float(x or 0), 2)


def validate_mode(mode: str) -> InvoiceMode:
    if mode not in ("client_business", "practice_fee"):
        raise ValueError(f"Unsupported invoicing mode: {mode!r}")
    return mode  # type: ignore[return-value]


def compute_totals(
    items: list[dict],
    inter_state: bool = False,
    mode: InvoiceMode = "client_business",
) -> dict:
    """Per-line: taxable = qty*rate*(1-disc); CGST=SGST=taxable*rate/2 or IGST."""
    validate_mode(mode)
    lines, taxable = [], 0.0
    cgst = sgst = igst = 0.0
    for it in items:
        qty = float(it.get("qty", 1))
        rate = float(it.get("rate", 0))
        disc = float(it.get("discount_pct", 0))
        gr = float(it.get("gst_rate", 18.0 if mode == "practice_fee" else 0.0))
        if qty <= 0 or rate < 0 or not 0 <= disc <= 100 or gr < 0:
            raise ValueError("Invalid item qty/rate/discount/gst_rate")
        tx = _r(qty * rate * (1 - disc / 100))
        tax = _r(tx * gr / 100)
        if inter_state:
            igst = _r(igst + tax)
            ln = {"cgst": 0.0, "sgst": 0.0, "igst": tax}
        else:
            half = _r(tax / 2)
            other_half = _r(tax - half)
            cgst = _r(cgst + half)
            sgst = _r(sgst + other_half)
            ln = {"cgst": half, "sgst": other_half, "igst": 0.0}
        ln.update({"taxable": tx, "tax": tax, "total": _r(tx + tax)})
        if mode == "practice_fee":
            ln["sac_code"] = str(it.get("sac_code") or PRACTICE_SAC_CODE)
        lines.append(ln)
        taxable = _r(taxable + tx)
    total_tax = _r(cgst + sgst + igst)
    grand = _r(taxable + total_tax)
    out = {
        "lines": lines,
        "taxable_value": taxable,
        "cgst": _r(cgst),
        "sgst": _r(sgst),
        "igst": _r(igst),
        "total_tax": total_tax,
        "grand_total": grand,
    }
    if mode == "practice_fee":
        out["mode"] = "practice_fee"
        out["sac_code"] = PRACTICE_SAC_CODE
    return out


def compute_practice_fee_totals(
    amount: float = 0.0,
    gst_rate: float = 18.0,
    inter_state: bool = False,
    items: Optional[list[dict]] = None,
) -> dict:
    """Compute SAC 9982 + CGST/SGST/IGST totals for CA practice fee invoices."""
    if items:
        res = compute_totals(items, inter_state=inter_state, mode="practice_fee")
    else:
        amt = float(amount or 0)
        gr = float(gst_rate if gst_rate is not None else 18.0)
        if amt < 0 or gr < 0:
            raise ValueError("Invalid practice fee amount or gst_rate")
        res = compute_totals(
            [{"qty": 1, "rate": amt, "gst_rate": gr, "sac_code": PRACTICE_SAC_CODE}],
            inter_state=inter_state,
            mode="practice_fee",
        )
    res["amount"] = res["taxable_value"]
    res["tax_amount"] = res["total_tax"]
    res["total_amount"] = res["grand_total"]
    return res


def next_number(last_seq: int, prefix: str, fy: str) -> tuple[str, int]:
    seq = int(last_seq or 0) + 1
    return f"{prefix}-{fy}-{seq:04d}", seq


def default_prefix_for_mode(mode: InvoiceMode, kind: str = "sale") -> str:
    validate_mode(mode)
    if mode == "practice_fee":
        return "PI"
    if kind == "credit_note":
        return "CN"
    if kind == "debit_note":
        return "DN"
    return "INV"


async def allocate_invoice_number(
    db,
    firm_id,
    scope_id,
    prefix: str,
    fy: str,
) -> tuple[str, int]:
    """Consolidated sequential numbering in `db.counters` keyed by (firm_id, scope_id, prefix, fy)."""
    query = {
        "firm_id": str(firm_id),
        "scope_id": str(scope_id),
        "prefix": prefix,
        "fy": fy,
    }
    doc = await db.counters.find_one_and_update(
        query,
        {"$inc": {"seq": 1}, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
        upsert=True,
        return_document=True,
    )
    seq = int((doc or {}).get("seq", 1))
    return f"{prefix}-{fy}-{seq:04d}", seq


def transition(status: str, to: str, mode: InvoiceMode = "client_business") -> str:
    validate_mode(mode)
    table = PRACTICE_VALID_TRANSITIONS if mode == "practice_fee" else VALID_TRANSITIONS
    if to not in table.get(status, set()):
        raise ValueError(f"Illegal transition {status} -> {to}")
    return to


def apply_payment(
    invoice: dict,
    amount: float,
    mode: Optional[InvoiceMode] = None,
) -> dict:
    """Apply a receipt; returns updated copy with status, paid_total/paid_amount, and balance."""
    if amount <= 0:
        raise ValueError("Payment must be positive")
    inferred_mode: InvoiceMode = mode or (
        "practice_fee"
        if invoice.get("mode") == "practice_fee"
        or ("total_amount" in invoice and "grand_total" not in invoice)
        else "client_business"
    )
    validate_mode(inferred_mode)
    inv = dict(invoice)

    if inferred_mode == "practice_fee":
        total = _r(inv.get("total_amount", inv.get("grand_total", 0)))
        already_paid = _r(inv.get("paid_amount", inv.get("paid_total", 0)))
        paid = _r(already_paid + amount)
        if paid - total > 0.01:
            raise ValueError("Payment exceeds balance")
        bal = max(_r(total - paid), 0.0)
        inv["mode"] = "practice_fee"
        inv["paid_amount"] = paid
        inv["paid_total"] = paid
        inv["balance"] = bal
        inv["status"] = "PAID" if bal <= 0.01 else "PARTIAL"
        return inv

    grand = _r(inv.get("grand_total", 0))
    paid = _r(inv.get("paid_total", 0) + amount)
    if paid - grand > 0.01:
        raise ValueError("Payment exceeds balance")
    inv["paid_total"] = paid
    inv["balance"] = _r(grand - paid)
    if inv["balance"] <= 0.01:
        inv["status"] = "paid" if inv.get("status") != "draft" else inv.get("status")
        if inv["status"] in ("sent", "viewed", "partially_paid", "overdue"):
            inv["status"] = "paid"
    elif inv.get("status") in ("sent", "viewed", "overdue"):
        inv["status"] = "partially_paid"
    return inv


def build_invoice_payload(
    mode: InvoiceMode = "client_business",
    items: Optional[list[dict]] = None,
    amount: float = 0.0,
    gst_rate: float = 18.0,
    inter_state: bool = False,
    last_seq: int = 0,
    fy: str = "2024-25",
    prefix: Optional[str] = None,
    kind: str = "sale",
) -> dict:
    """Unified builder for either `client_business` or `practice_fee` invoice payloads."""
    validate_mode(mode)
    pref = prefix or default_prefix_for_mode(mode, kind)
    number, seq = next_number(last_seq, pref, fy)

    if mode == "practice_fee":
        totals = compute_practice_fee_totals(
            amount=amount,
            gst_rate=gst_rate,
            inter_state=inter_state,
            items=items,
        )
        return {
            "mode": "practice_fee",
            "invoice_number": number,
            "number": number,
            "seq": seq,
            "sac_code": PRACTICE_SAC_CODE,
            "inter_state": bool(inter_state),
            "amount": totals["amount"],
            "taxable_value": totals["taxable_value"],
            "cgst": totals["cgst"],
            "sgst": totals["sgst"],
            "igst": totals["igst"],
            "tax_amount": totals["tax_amount"],
            "total_tax": totals["total_tax"],
            "total_amount": totals["total_amount"],
            "grand_total": totals["grand_total"],
            "paid_amount": 0.0,
            "balance": totals["total_amount"],
            "status": "ISSUED",
            "computed": totals,
        }

    if not items:
        raise ValueError("items are required for client_business invoice")
    totals = compute_totals(items, inter_state=inter_state, mode="client_business")
    return {
        "mode": "client_business",
        "kind": kind,
        "number": number,
        "seq": seq,
        "inter_state": bool(inter_state),
        "items": items,
        "computed": totals,
        "taxable_value": totals["taxable_value"],
        "cgst": totals["cgst"],
        "sgst": totals["sgst"],
        "igst": totals["igst"],
        "total_tax": totals["total_tax"],
        "grand_total": totals["grand_total"],
        "paid_total": 0.0,
        "balance": totals["grand_total"],
        "status": "draft",
    }


def invoice_journals(inv: dict, mode: Optional[InvoiceMode] = None) -> list[dict] | None:
    """Accounting legs for a posted client_business sale/purchase invoice.

    Practice fee invoices (`mode == 'practice_fee'` or `sac_code == '9982'`) NEVER
    generate client COA journal entries (they post solely to `db.practice_receipts`).
    """
    resolved_mode = mode or inv.get("mode")
    if resolved_mode == "practice_fee" or (
        inv.get("sac_code") == PRACTICE_SAC_CODE and "invoice_number" in inv and "kind" not in inv
    ):
        return None
    grand = _r(inv.get("grand_total", 0))
    if grand <= 0:
        return None
    tax = _r(inv.get("total_tax", 0))
    net = _r(grand - tax)
    if inv.get("kind", "sale") == "purchase":
        return [
            {"account_code": "5000", "debit": net, "credit": 0},
            {"account_code": "1200", "debit": tax, "credit": 0},
            {"account_code": "2000", "debit": 0, "credit": grand},
        ]
    return [
        {"account_code": "1100", "debit": grand, "credit": 0},
        {"account_code": "4000", "debit": 0, "credit": net},
        {"account_code": "2100", "debit": 0, "credit": tax},
    ]
