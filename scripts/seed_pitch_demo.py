"""Seed a coherent, isolated pitch-demo workspace via the public APIs.

Synthetic data only (fictional PANs/GSTINs are format-valid demo values).
Creates: firm-owner demo account, 3 clients, compliance tasks (one overdue),
a practice-fee invoice, a GST notice, a portal document request, an
engagement letter awaiting client approval, and a linked client-portal user.

Usage (backend on :8000 with its own DB — never point at production):
    python scripts/seed_pitch_demo.py
Env: PITCH_API_URL (default http://localhost:8000/api)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta

import requests

API = os.environ.get("PITCH_API_URL", "http://localhost:8000/api")
OWNER = {"email": "demo.owner@taxshield.demo", "name": "CA Demo Partner", "password": "DemoPitch2026!"}
CLIENT_USER = {"email": "demo.client@apex.demo", "name": "Apex CFO (Demo)", "password": "DemoClient2026!"}
TODAY = date.today()


def call(method, path, token=None, **kw):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.request(method, f"{API}{path}", headers=headers, timeout=30, **kw)
    return r


def auth(user):
    r = call("POST", "/register", json=user)
    if r.status_code != 200:
        r = call("POST", "/login", json={"email": user["email"], "password": user["password"]})
    assert r.status_code == 200, (r.status_code, r.text[:300])
    return r.json()["access_token"]


def must(r, label):
    assert r.status_code in (200, 201), (label, r.status_code, r.text[:300])
    return r.json()


def main():
    token = auth(OWNER)
    print("owner token ok")

    clients = {}
    specs = [
        ("apex", {"name": "Apex Precision Pvt Ltd", "entity_type": "pvt_ltd", "pan": "AABCA1234F",
                  "gstin": "27AABCA1234F1Z5", "tan": "MUMA12345B", "email": "demo.client@apex.demo",
                  "phone": "+91 9820011223", "business_activity": "Precision engineering components",
                  "financial_year": "2025-26", "tax_audit_applicable": True,
                  "responsible_partner": "CA Demo Partner", "assigned_accountant": "Demo Accountant"}),
        ("zenith", {"name": "Zenith Retail LLP", "entity_type": "llp", "pan": "AABCZ5678K",
                    "gstin": "29AABCZ5678K2Z6", "email": "accounts@zenithretail.demo",
                    "business_activity": "Retail trading", "financial_year": "2025-26",
                    "responsible_partner": "CA Demo Partner", "assigned_accountant": "Demo Accountant"}),
        ("ramesh", {"name": "Ramesh Individual", "entity_type": "individual", "pan": "AABPR1234F",
                    "email": "ramesh@personal.demo", "phone": "+91 9810011223",
                    "business_activity": "Salaried — IT services", "financial_year": "2025-26",
                    "responsible_partner": "CA Demo Partner", "assigned_accountant": "Demo Accountant"}),
    ]
    for key, payload in specs:
        body = must(call("POST", "/practice/clients", token, json=payload), f"client {key}")
        clients[key] = body.get("id") or body.get("_id")
        print(f"client {key}: {clients[key]}")

    apex = clients["apex"]

    tasks = [
        {"title": "GSTR-3B filing — current month", "client_id": apex, "client_name": "Apex Precision Pvt Ltd",
         "service_category": "gst", "period": "2025-26",
         "due_date": (TODAY - timedelta(days=2)).isoformat(), "priority": "high"},
        {"title": "TDS Form 26Q preparation & review", "client_id": apex, "client_name": "Apex Precision Pvt Ltd",
         "service_category": "tds", "period": "Q3 FY2025-26",
         "due_date": (TODAY + timedelta(days=9)).isoformat(), "priority": "medium"},
        {"title": "ITR computation & regime comparison", "client_id": clients["ramesh"],
         "client_name": "Ramesh Individual", "service_category": "income_tax",
         "period": "AY2026-27", "due_date": (TODAY + timedelta(days=24)).isoformat(), "priority": "medium"},
    ]
    for t in tasks:
        must(call("POST", "/practice/tasks", token, json=t), f"task {t['title']}")
    print("tasks created (1 overdue)")

    inv = must(call("POST", "/practice/finance/invoices", token, json={
        "client_id": apex, "client_name": "Apex Precision Pvt Ltd",
        "services": ["GST filings FY2025-26", "TDS returns", "Statutory audit support"],
        "amount": 85000, "gst_rate": 18, "due_date": (TODAY + timedelta(days=15)).isoformat(),
    }), "invoice")
    print("invoice:", inv.get("invoice_number"))

    notice = must(call("POST", "/practice/notices", token, json={
        "client_id": apex, "domain": "GST", "reference_number": "DEMO/GST/2026/01",
        "issuing_authority": "GST Officer, Mumbai", "subject": "Mismatch in GSTR-1 vs books (demo)",
        "reply_deadline": (TODAY + timedelta(days=12)).isoformat(),
    }), "notice")
    print("notice:", notice.get("id"))

    letter = must(call("POST", "/practice/pro/portal/engagement-letters", token, json={
        "client_id": apex, "title": "FY2025-26 Engagement Letter (Demo)",
        "summary": "Scope: bookkeeping review, GST/TDS filings, statutory audit support.",
    }), "engagement letter")
    print("engagement letter pending approval:", letter.get("id"))

    docreq = must(call("POST", "/practice/pro/portal/doc-requests", token, json={
        "client_id": apex, "title": "Bank statement (current month)",
        "description": "Current account statement PDF for reconciliation.",
        "due_date": (TODAY + timedelta(days=5)).isoformat(),
    }), "doc request")
    print("doc request:", docreq.get("id"))

    report = must(call("POST", "/practice/pro/portal/reports", token, json={
        "client_id": apex, "title": "GST reconciliation summary (demo)",
        "report_type": "GST_RECON", "reference": "DEMO-RECON-001",
    }), "report delivery")
    print("delivered report:", report.get("id"))

    member = call("POST", "/rbac/members", token, json={
        "email": CLIENT_USER["email"], "name": CLIENT_USER["name"], "role": "client",
        "password": CLIENT_USER["password"], "client_ids": [apex],
    })
    print(f"client portal user: HTTP {member.status_code} {member.text[:160]}")

    print(json.dumps({
        "demo_owner": OWNER["email"], "demo_owner_password": OWNER["password"],
        "demo_client_user": CLIENT_USER["email"], "demo_client_password": CLIENT_USER["password"],
        "clients": clients, "note": "Synthetic pitch data only — run against a DEMO database, never production.",
    }, indent=2))


if __name__ == "__main__":
    main()
