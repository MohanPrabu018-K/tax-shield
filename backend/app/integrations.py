"""Phase 13 — integrations: honest status + real exports. No simulated filings.

Anything not officially available returns status 'not_available' with a reason —
never a fake success. Real: CSV/JSON self-exports (Tally/Excel-compatible CSV).
"""
import csv
import io


INTEGRATIONS = [
    {"key": "excel_export", "label": "Excel/CSV export", "status": "available",
     "note": "CSV opens in Excel; no paid dependency."},
    {"key": "tally", "label": "Tally Prime live ODBC/server sync", "status": "not_available",
     "note": "Live TallyPrime server/ODBC sync is not claimed. Use Tally XML import/export meanwhile."},
    {"key": "tally_xml_roundtrip", "label": "Tally XML round-trip exchange", "status": "available",
     "note": "Tally XML import/export file exchange & reconciliation."},
    {"key": "einvoice", "label": "e-Invoice", "status": "not_available",
     "note": "Only when official free access exists. DEMO flows would be labelled."},
    {"key": "ewaybill", "label": "e-Way Bill", "status": "not_available",
     "note": "Only when official free access exists."},
    {"key": "whatsapp", "label": "WhatsApp Business API", "status": "not_available",
     "note": "Core uses browser/system share + copy/download. Adapter interface reserved."},
    {"key": "mock_whatsapp", "label": "WhatsApp notification adapter (mock)", "status": "available",
     "note": "Deterministic mock WhatsApp provider for development, consent & audit testing."},
    {"key": "email", "label": "Email provider", "status": "not_available",
     "note": "Core uses in-app + browser notifications. Provider adapter reserved."},
    {"key": "mock_email", "label": "Email notification adapter (mock)", "status": "available",
     "note": "Deterministic mock email provider for development, consent & audit testing."},
    {"key": "mock_payment_gateway", "label": "Payment gateway adapter (mock)", "status": "available",
     "note": "Deterministic mock payment gateway for SaaS billing & GST invoice testing."},
]


def integration_status() -> list[dict]:
    return [dict(i) for i in INTEGRATIONS]


def to_csv(rows: list[dict], columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    return buf.getvalue()


TX_COLUMNS = ["date", "description", "amount", "transaction_type", "category",
              "source", "tax_deducted"]
INVOICE_COLUMNS = ["number", "customer", "date", "due_date", "taxable_value",
                   "total_tax", "grand_total", "status"]
PARTY_COLUMNS = ["name", "kind", "gstin", "phone", "address"]
