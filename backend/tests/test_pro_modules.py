"""Offline tests for Phase 9 (Vault/MCA/Advance Tax/Doc Intelligence),
Phase 10 (Client Portal 2.0), Phase 8 statutory wiring, and main-app routing.

Synthetic data only. Runs 100% offline: mongomock_motor + FastAPI TestClient.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path
import sys

from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import database as db_mod
from app import pro_api, pro_modules as PM, rbac as rbac_mod, statutory_api
from app.auth import get_current_active_user
from app.models import UserInDB


def _make_user(email, name):
    u = UserInDB(email=email, name=name, is_active=True, financial_year="2025-26", hashed_password="x")
    u.id = ObjectId()
    return u


def _build(monkeypatch):
    db = AsyncMongoMockClient()["tax_shield_pro_test"]

    async def _fake():
        return db

    monkeypatch.setattr(db_mod, "get_database", _fake)
    monkeypatch.setattr(rbac_mod, "get_database", _fake)
    monkeypatch.setattr(pro_api, "get_database", _fake)
    monkeypatch.setattr(statutory_api, "get_database", _fake)

    actor = {"user": None}
    app = FastAPI()
    app.include_router(pro_api.router)
    app.include_router(statutory_api.router)
    app.dependency_overrides[get_current_active_user] = lambda: actor["user"]
    return db, TestClient(app), actor


def _seed(db):
    async def _run():
        org_id = ObjectId()
        now = datetime.utcnow()
        await db.organizations.insert_one({
            "_id": org_id, "name": "Mehta & Co", "plan": "enterprise",
            "trial_ends_at": now - timedelta(days=3), "created_at": now,
        })
        users = {
            "owner": _make_user("owner@mehtaca.in", "CA Owner"),
            "partner": _make_user("partner@mehtaca.in", "CA Partner"),
            "tax": _make_user("tax@mehtaca.in", "Tax Spec"),
            "acct": _make_user("acct@mehtaca.in", "Accountant"),
            "client": _make_user("cfo@apex.in", "Client CFO"),
            "outsider": _make_user("outsider@other.in", "Other Firm Owner"),
        }
        await db.users.insert_many(
            [{"_id": u.id, "email": u.email, "name": u.name, "is_active": True} for u in users.values()]
        )
        await db.memberships.insert_many([
            {"organization_id": org_id, "user_id": users["owner"].id, "role": "firm_owner", "active": True},
            {"organization_id": org_id, "user_id": users["partner"].id, "role": "partner", "active": True},
            {"organization_id": org_id, "user_id": users["tax"].id, "role": "tax_specialist", "active": True},
            {"organization_id": org_id, "user_id": users["acct"].id, "role": "accountant", "active": True},
            {"organization_id": org_id, "user_id": users["client"].id, "role": "client", "active": True},
        ])
        # owner/partner = enterprise; tax/acct/client = professional
        subs = []
        for key in ("owner", "partner"):
            subs.append({"organization_id": org_id, "user_id": users[key].id, "plan": "enterprise",
                         "status": "ACTIVE", "explicit_plan": True, "history": []})
        for key in ("tax", "acct", "client"):
            subs.append({"organization_id": org_id, "user_id": users[key].id, "plan": "professional",
                         "status": "ACTIVE", "explicit_plan": True, "history": []})
        await db.subscriptions.insert_many(subs)

        client_a = ObjectId()
        client_b = ObjectId()
        await db.clients.insert_many([
            {"_id": client_a, "organization_id": org_id, "user_id": users["partner"].id,
             "name": "Apex Precision Pvt Ltd", "pan": "AABCA1234F", "email": "cfo@apex.in",
             "client_user_id": users["client"].id, "internal_note": "SECRET-MARGIN-NOTE"},
            {"_id": client_b, "organization_id": org_id, "user_id": users["partner"].id,
             "name": "Zenith Retail LLP", "pan": "AABCZ5678K", "email": "accounts@zenith.in"},
        ])
        await db.client_assignments.insert_many([
            {"organization_id": org_id, "client_id": str(client_a), "user_id": users["tax"].id},
            {"organization_id": org_id, "client_id": str(client_a), "user_id": users["acct"].id},
        ])
        other_org = ObjectId()
        await db.organizations.insert_one({"_id": other_org, "name": "Other Firm", "plan": "enterprise",
                                           "trial_ends_at": now - timedelta(days=3)})
        await db.memberships.insert_one({"organization_id": other_org, "user_id": users["outsider"].id,
                                         "role": "firm_owner", "active": True})
        await db.subscriptions.insert_one({"organization_id": other_org, "user_id": users["outsider"].id,
                                           "plan": "enterprise", "status": "ACTIVE", "explicit_plan": True, "history": []})
        other_client = ObjectId()
        await db.clients.insert_one({"_id": other_client, "organization_id": other_org,
                                     "user_id": users["outsider"].id, "name": "Outsider Co",
                                     "pan": "AAACO1111K", "email": "x@outsider.in"})
        return org_id, client_a, client_b, other_client

    org_id, client_a, client_b, other_client = asyncio.run(_run())
    return org_id, client_a, client_b, other_client


@pytest.fixture()
def env(monkeypatch):
    db, client, actor = _build(monkeypatch)
    org_id, client_a, client_b, other_client = _seed(db)
    users = {}

    async def _load():
        for key in ("owner", "partner", "tax", "acct", "client", "outsider"):
            doc = await db.users.find_one({"email": {
                "owner": "owner@mehtaca.in", "partner": "partner@mehtaca.in", "tax": "tax@mehtaca.in",
                "acct": "acct@mehtaca.in", "client": "cfo@apex.in", "outsider": "outsider@other.in",
            }[key]})
            u = UserInDB(email=doc["email"], name=doc["name"], is_active=True,
                         financial_year="2025-26", hashed_password="x")
            u.id = doc["_id"]
            users[key] = u

    asyncio.run(_load())

    def as_user(key):
        actor["user"] = users[key]

    return db, client, as_user, client_a, client_b, other_client


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------

def test_advance_tax_schedule_math_and_reconciliation():
    sched = PM.compute_advance_schedule(400000, "2025-26", "standard")
    assert [s["cumulative_percent"] for s in sched] == [15, 45, 75, 100]
    assert [s["cumulative_due"] for s in sched] == [60000.0, 180000.0, 300000.0, 400000.0]
    assert sched[0]["due_date"] == "2025-06-15" and sched[-1]["due_date"] == "2026-03-15"
    recon = PM.reconcile_advance_tax(sched, [
        {"bsr_code": "1234567", "challan_serial": "001", "date": "2025-06-10", "amount": 60000},
        {"bsr_code": "1234567", "challan_serial": "002", "date": "2026-03-10", "amount": 200000},
    ])
    assert recon["total_challan_paid"] == 260000
    assert recon["balance_payable"] == 140000
    assert recon["instalments"][0]["status"] == "PAID"
    assert recon["instalments"][-1]["status"] == "SHORTFALL"
    assert recon["interest_234b_234c"] == "FLAGGED_FOR_FILING_COMPUTATION"
    assert PM.validate_challan({"bsr_code": "12", "challan_serial": "x", "amount": 0, "date": ""})


def test_doc_extraction_is_draft_and_never_authoritative():
    text = "FORM 16\nEmployer: Acme Ltd\nTotal Income 1450000\nTDS deducted 42000\nPAN: AABCA1234F"
    out = PM.extract_fields_from_text(text, "salary_slip")
    assert out["authoritative"] is False and out["needs_human_confirmation"] is True
    assert out["fields"]["pan"]["value"] == "AABCA1234F"
    assert out["fields"]["tds_deducted"]["value"] == 42000.0


def test_portal_sanitizer_strips_internal_fields():
    dirty = {"name": "Apex", "internal_note": "x", "realization_margin": 5,
             "nested": [{"staff_note": "y", "ok": 1}]}
    clean = PM.sanitize_client_view(dirty)
    assert clean == {"name": "Apex", "nested": [{"ok": 1}]}


# ---------------------------------------------------------------------------
# 9.1 Vault
# ---------------------------------------------------------------------------

def test_vault_create_masked_reveal_revoke_and_no_secret_leak(env):
    db, client, as_user, client_a, client_b, _ = env
    as_user("owner")
    r = client.post("/api/practice/pro/vault", json={
        "label": "Director DSC - Apex", "holder_name": "R. Kapoor",
        "credential_type": "DSC_CLASS_3_SIGN", "client_id": str(client_a),
        "expiry_date": (date.today() + timedelta(days=20)).isoformat(),
        "secret": "PortalPass#2026xyz",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert "secret" not in body and "secret_encrypted" not in body
    assert body["secret_masked"].endswith("xyz")
    assert body["expiry_status"] == "EXPIRING_30D" and body["reminder_due"] is True
    assert "PortalPass#2026xyz" not in r.text

    listing = client.get("/api/practice/pro/vault").json()
    assert listing["items"][0]["secret_masked"] == body["secret_masked"]

    rev = client.get("/api/practice/pro/vault/expiring?within_days=30").json()
    assert rev["count"] == 1

    reveal = client.post(f"/api/practice/pro/vault/{body['id']}/reveal", json={})
    assert reveal.status_code == 200, reveal.text
    assert reveal.json()["secret"] == "PortalPass#2026xyz"

    # Tax specialist: lacks vault permission (and professional plan) -> 403
    as_user("tax")
    assert client.post(f"/api/practice/pro/vault/{body['id']}/reveal", json={}).status_code == 403
    assert client.get("/api/practice/pro/vault").status_code in (403,)

    as_user("owner")
    assert client.request("DELETE", f"/api/practice/pro/vault/{body['id']}").status_code == 200
    assert client.post(f"/api/practice/pro/vault/{body['id']}/reveal", json={}).status_code == 422

    # Audit log must never contain the secret
    logs = asyncio.run(db.audit_events.find({}).to_list(None))
    assert all("PortalPass#2026xyz" not in str(l) for l in logs)


def test_vault_rejects_private_key_material_and_bad_type(env):
    _, client, as_user, client_a, _, _ = env
    as_user("owner")
    pem = "-----" + "BEGIN PRIVATE KEY-----\nABC123"
    r = client.post("/api/practice/pro/vault", json={"label": "X", "secret": pem})
    assert r.status_code == 422
    r2 = client.post("/api/practice/pro/vault", json={"label": "X", "credential_type": "NOPE"})
    assert r2.status_code == 422


# ---------------------------------------------------------------------------
# 9.2 MCA tracker
# ---------------------------------------------------------------------------

def test_mca_entity_and_filing_lifecycle(env):
    _, client, as_user, client_a, client_b, _ = env
    as_user("partner")
    bad = client.post("/api/practice/pro/mca/entities", json={
        "client_id": str(client_a), "company_name": "Apex", "cin": "BAD",
        "directors": [{"name": "R K", "din": "123"}],
    })
    assert bad.status_code == 422 and len(bad.json()["detail"]["errors"]) == 2

    ok = client.post("/api/practice/pro/mca/entities", json={
        "client_id": str(client_a), "company_name": "Apex Precision Pvt Ltd",
        "cin": "L17110MH1973PLC019786",
        "directors": [{"name": "R Kapoor", "din": "01234567"}],
    })
    assert ok.status_code == 200, ok.text
    dup = client.post("/api/practice/pro/mca/entities", json={
        "client_id": str(client_a), "company_name": "Apex", "directors": [],
    })
    assert dup.status_code == 409

    filing = client.post("/api/practice/pro/mca/filings", json={
        "client_id": str(client_a), "form_code": "AOC-4", "financial_year": "2025-26",
        "due_date": "2026-10-29",
    })
    assert filing.status_code == 200, filing.text
    fid = filing.json()["id"]
    assert len(filing.json()["checklist"]) == 6

    early = client.post(f"/api/practice/pro/mca/filings/{fid}/complete", json={"srn": "AA1234567"})
    assert early.status_code == 422  # checklist incomplete

    for i in range(6):
        rr = client.patch(f"/api/practice/pro/mca/filings/{fid}/checklist",
                          json={"item_index": i, "done": True})
        assert rr.status_code == 200, rr.text
    done = client.post(f"/api/practice/pro/mca/filings/{fid}/complete", json={"srn": "AA1234567"})
    assert done.status_code == 200 and done.json()["status"] == "FILED"

    # Unassigned client for tax specialist (partner is firm-wide; tax is assigned only to A)
    as_user("tax")
    assert client.post("/api/practice/pro/mca/filings", json={
        "client_id": str(client_b), "form_code": "AOC-4"}).status_code == 403


# ---------------------------------------------------------------------------
# 9.3 Advance tax API
# ---------------------------------------------------------------------------

def test_advance_tax_api_flow_and_acl(env):
    _, client, as_user, client_a, client_b, _ = env
    as_user("tax")
    r = client.post("/api/practice/pro/advance-tax/schedules", json={
        "client_id": str(client_a), "financial_year": "2025-26",
        "regime": "standard", "estimated_tax": 400000})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert r.json()["reconciliation"]["balance_payable"] == 400000

    ch = client.post(f"/api/practice/pro/advance-tax/schedules/{sid}/challans", json={
        "bsr_code": "1234567", "challan_serial": "00123", "date": "2025-06-10", "amount": 60000})
    assert ch.status_code == 200, ch.text
    assert ch.json()["reconciliation"]["instalments"][0]["status"] == "PAID"

    bad = client.post(f"/api/practice/pro/advance-tax/schedules/{sid}/challans", json={
        "bsr_code": "1", "challan_serial": "x", "amount": -5})
    assert bad.status_code == 422

    dup = client.post("/api/practice/pro/advance-tax/schedules", json={
        "client_id": str(client_a), "financial_year": "2025-26", "estimated_tax": 1})
    assert dup.status_code == 409

    # Cross-client ACL: tax specialist not assigned to Zenith
    assert client.post("/api/practice/pro/advance-tax/schedules", json={
        "client_id": str(client_b), "financial_year": "2025-26", "estimated_tax": 1}).status_code == 403


# ---------------------------------------------------------------------------
# 9.4 Doc intelligence API
# ---------------------------------------------------------------------------

def test_doc_intel_draft_confirm_and_correction_history(env):
    _, client, as_user, client_a, _, _ = env
    as_user("acct")
    r = client.post("/api/practice/pro/doc-intel/from-text", json={
        "filename": "Form16_Apex.pdf", "client_id": str(client_a),
        "text": "FORM 16 Total Income 1450000 TDS deducted 9999 PAN: AABCA1234F",
    })
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["status"] == "DRAFT_EXTRACTION" and doc["authoritative"] is False
    assert doc["extraction"]["fields"]["tds_deducted"]["value"] == 9999.0

    fields = dict(doc["extraction"]["fields"])
    fields["tds_deducted"] = {"value": 42000.0, "confidence": "HIGH", "evidence": "human checked Form 16 Part A"}
    conf = client.post(f"/api/practice/pro/doc-intel/{doc['id']}/confirm", json={"fields": fields})
    assert conf.status_code == 200, conf.text
    assert conf.json()["status"] == "HUMAN_CONFIRMED"
    assert conf.json()["corrections"][0]["field"] == "tds_deducted"
    assert conf.json()["corrections"][0]["confirmed_value"] == 42000.0

    # Viewer-like client role lacks docs:write
    as_user("client")
    assert client.post("/api/practice/pro/doc-intel/from-text", json={
        "filename": "x.pdf", "text": "Total Income 1"}).status_code == 403


# ---------------------------------------------------------------------------
# Phase 10 portal
# ---------------------------------------------------------------------------

def test_portal2_sanitized_scoped_and_approval_flow(env):
    db, client, as_user, client_a, client_b, other_client = env

    org_id = asyncio.run(_seed_org_id(db))
    asyncio.run(_seed_portal_rows(db, org_id, client_a))

    as_user("partner")
    letter = client.post("/api/practice/pro/portal/engagement-letters", json={
        "client_id": str(client_a), "title": "FY 2025-26 Engagement Letter"})
    assert letter.status_code == 200, letter.text
    lid = letter.json()["id"]
    assert letter.json()["esign"]["legally_valid_signature"] is False

    as_user("client")
    dash = client.get("/api/practice/pro/portal/dashboard")
    assert dash.status_code == 200, dash.text
    body = dash.json()
    assert body["client_name"] == "Apex Precision Pvt Ltd"
    assert body["pending_engagement_letters"][0]["id"] == lid
    assert body["open_invoices"][0]["invoice_number"] == "INV-101"
    assert "SECRET-MARGIN-NOTE" not in dash.text and "realization_margin" not in dash.text
    assert body["compliance"]["upcoming"][0]["title"] == "GSTR-1 Sep 2025"

    appr = client.post(f"/api/practice/pro/portal/engagement-letters/{lid}/approve", json={})
    assert appr.status_code == 200, appr.text
    assert appr.json()["status"] == "APPROVAL_RECORDED"
    assert "NOT a legally valid" in appr.json()["esign_disclaimer"]

    comment = client.post("/api/practice/pro/portal/comments", json={"body": "Uploaded bank statement"})
    assert comment.status_code == 200, comment.text
    upload = client.post("/api/practice/pro/portal/uploads", json={
        "filename": "statement.pdf", "mime_type": "application/pdf", "size_bytes": 12000})
    assert upload.status_code == 200, upload.text

    # Client cannot self-assign to another client: dashboard must never leak client_b data
    assert "Zenith" not in client.get("/api/practice/pro/portal/dashboard").text

    as_user("outsider")
    # Other-org owner previews only their own org - never Apex data
    other_dash = client.get("/api/practice/pro/portal/dashboard")
    assert other_dash.status_code == 200
    assert "Apex" not in other_dash.text and "INV-101" not in other_dash.text


async def _seed_org_id(db):
    org = await db.organizations.find_one({"name": "Mehta & Co"})
    return org["_id"]


async def _seed_portal_rows(db, org_id, client_a):
    await db.doc_requests.insert_one({
        "organization_id": org_id, "client_id": str(client_a),
        "title": "Bank Statement Sep 2025", "status": "requested",
        "internal_note": "chase weekly",
    })
    await db.tasks.insert_one({
        "organization_id": org_id, "client_id": str(client_a),
        "title": "GSTR-1 Sep 2025", "status": "OPEN",
        "due_date": (date.today() + timedelta(days=5)).isoformat(),
    })
    await db.practice_invoices.insert_one({
        "organization_id": org_id, "client_id": str(client_a), "invoice_number": "INV-101",
        "total_amount": 25000, "status": "ISSUED", "realization_margin": 0.4,
    })


# ---------------------------------------------------------------------------
# Wiring: production app must expose every Professional route family
# ---------------------------------------------------------------------------

def test_main_app_routes_registered():
    from app.main import app as main_app

    paths = {getattr(r, "path", "") for r in main_app.routes}
    for prefix in ("/api/practice/notices", "/api/practice/compliance", "/api/practice/tally",
                   "/api/practice/migration", "/api/practice/comms", "/api/practice/statutory",
                   "/api/practice/pro/vault", "/api/practice/pro/mca", "/api/practice/pro/advance-tax",
                   "/api/practice/pro/doc-intel", "/api/practice/pro/portal"):
        assert any(p.startswith(prefix) for p in paths), f"missing routes for {prefix}"


def test_xxe_inside_xlsx_rejected_now():
    import io
    import zipfile

    from app.migration import parse_xlsx_bytes

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/worksheets/sheet1.xml",
                    '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><worksheet/>')
    with pytest.raises(ValueError, match="Unsafe XML"):
        parse_xlsx_bytes(buf.getvalue())
