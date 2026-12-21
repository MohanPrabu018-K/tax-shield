"""Milestone M1 tests — SaaS packaging, billing, GST invoices, two-mode invoicing,
mixed-schema practice adapters, and database index creation.

Runs 100% offline using mongomock_motor (no external MongoDB or network required).
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from bson import ObjectId
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import commerce as C
from app import feature_flags as FF
from app import integrations as INT
from app import invoicing as INV
from app import practice as P
from app.auth import get_current_active_user
from app.config import settings
from app.database import create_indexes
from app.models import UserInDB


def _mock_db():
    client = AsyncMongoMockClient()
    return client["tax_shield_m1_test"]


def _make_user(email="owner@example.com", name="CA Owner"):
    u = UserInDB(
        email=email,
        name=name,
        is_active=True,
        financial_year="2024-25",
        hashed_password="x",
    )
    u.id = ObjectId()
    return u


# ---------------- 1. Plans & Packaging ----------------

def test_canonical_and_legacy_plans():
    # Canonical tiers exist with required seats, clients, storage_bytes, transactions
    starter = C.get_plan("STARTER")
    prof = C.get_plan("professional")
    ent = C.get_plan("ENTERPRISE")

    assert starter["limits"]["seats"] == 3
    assert starter["limits"]["clients"] == 25
    assert starter["limits"]["storage_bytes"] == 1024 * 1024 * 1024
    assert "clients" in starter["features"] and "tally_import" in starter["features"]
    assert "notices" not in starter["features"]

    assert prof["limits"]["seats"] == 15
    assert prof["limits"]["clients"] == 250
    assert prof["limits"]["storage_bytes"] == 25 * 1024 * 1024 * 1024
    assert {"notices", "audit_workpapers", "maker_checker", "tally_export", "practice_finance"} <= set(prof["features"])
    assert "dsc_vault" not in prof["features"]

    assert ent["limits"]["seats"] == 100
    assert ent["limits"]["clients"] == 5000
    assert ent["limits"]["storage_bytes"] == 250 * 1024 * 1024 * 1024
    assert {"multi_branch", "white_label", "webhooks", "dsc_vault", "mca_tracker"} <= set(ent["features"])

    # Legacy aliases preserved
    for pid in ("free", "starter", "business", "pro", "ca"):
        p = C.get_plan(pid)
        assert p["limits"]["transactions"] > 0
    assert C.canonical_tier("business") == "professional"
    assert C.canonical_tier("pro") == "professional"
    assert C.canonical_tier("ca") == "enterprise"
    assert C.normalize_plan_id("STARTER") == "starter"


# ---------------- 2. GST Calculation & MockPaymentGateway ----------------

def test_billing_gst_intra_vs_inter_state():
    # Intra-state (29 -> 29)
    intra = C.compute_billing_gst(249900, customer_gstin="29ABCDE1234F1Z5", taxshield_gstin="29AABCT1234F1Z5")
    assert intra["sac_code"] == "998314"
    assert intra["inter_state"] is False
    assert intra["igst_paise"] == 0
    assert intra["cgst_paise"] + intra["sgst_paise"] == round(249900 * 18 / 100)
    assert intra["total_paise"] == 249900 + intra["cgst_paise"] + intra["sgst_paise"]

    # Inter-state (29 -> 27)
    inter = C.compute_billing_gst(249900, customer_gstin="27ABCDE1234F1Z5", taxshield_gstin="29AABCT1234F1Z5")
    assert inter["inter_state"] is True
    assert inter["cgst_paise"] == 0 and inter["sgst_paise"] == 0
    assert inter["igst_paise"] == round(249900 * 18 / 100)
    assert inter["total_paise"] == 249900 + inter["igst_paise"]


def test_mock_payment_gateway_rejects_card_fields():
    gw = C.MockPaymentGateway()
    ord_res = gw.create_order(49900, meta={"plan_id": "starter"})
    assert ord_res["mock"] is True
    assert ord_res["order_id"].startswith("MOCK-ORD-")
    cap = gw.capture_payment(ord_res["order_id"], payload={"method": "mock_upi"})
    assert cap["status"] == "captured"
    assert cap["gateway_txn_ref"].startswith("MOCK-PAY-")

    for bad in (
        {"card_number": "4111111111111111"},
        {"cvv": "123"},
        {"payment": {"expiry": "12/28"}},
    ):
        with pytest.raises(ValueError, match="Forbidden payment field"):
            gw.capture_payment(ord_res["order_id"], payload=bad)


# ---------------- 3. require_plan_feature & Trial Window ----------------

def test_check_plan_feature_tiers_and_trial_window():
    async def _run():
        db = _mock_db()
        uid = ObjectId()
        org_id = ObjectId()
        await db.organizations.insert_one({
            "_id": org_id,
            "name": "Trial Firm",
            "trial_ends_at": datetime.utcnow() + timedelta(days=10),
        })
        await db.memberships.insert_one({
            "organization_id": org_id,
            "user_id": uid,
            "role": "firm_owner",
            "active": True,
        })

        # Untouched default 'free' + active org.trial_ends_at -> evaluation access granted
        res = await C.check_plan_feature(db, uid, "notices")
        assert res["granted"] is True and res["trial_evaluation"] is True

        # Expire the trial -> notices denied with 403 feature_not_entitled
        await db.organizations.update_one(
            {"_id": org_id},
            {"$set": {"trial_ends_at": datetime.utcnow() - timedelta(days=1)}},
        )
        with pytest.raises(HTTPException) as exc:
            await C.check_plan_feature(db, uid, "notices")
        assert exc.value.status_code == 403
        assert exc.value.detail["error"] == "feature_not_entitled"

        # Explicit Starter -> allows clients/tally_import, blocks notices/dsc_vault
        await db.subscriptions.update_one(
            {"user_id": uid},
            {"$set": {"plan": "starter", "status": "ACTIVE", "explicit_plan": True}},
        )
        assert (await C.check_plan_feature(db, uid, "tally_import"))["granted"] is True
        with pytest.raises(HTTPException) as exc2:
            await C.check_plan_feature(db, uid, "notices")
        assert exc2.value.status_code == 403

        # Explicit Professional -> allows notices/tally_export, blocks dsc_vault/mca_tracker
        await db.subscriptions.update_one({"user_id": uid}, {"$set": {"plan": "professional"}})
        assert (await C.check_plan_feature(db, uid, "notices"))["granted"] is True
        assert (await C.check_plan_feature(db, uid, "tally_export"))["granted"] is True
        with pytest.raises(HTTPException) as exc3:
            await C.check_plan_feature(db, uid, "dsc_vault")
        assert exc3.value.status_code == 403

        # Explicit Enterprise -> allows dsc_vault & multi_branch
        await db.subscriptions.update_one({"user_id": uid}, {"$set": {"plan": "enterprise"}})
        assert (await C.check_plan_feature(db, uid, "dsc_vault"))["granted"] is True
        assert (await C.check_plan_feature(db, uid, "multi_branch"))["granted"] is True

    asyncio.run(_run())


def test_seat_and_client_limits():
    async def _run():
        db = _mock_db()
        uid = ObjectId()
        org_id = ObjectId()
        await db.organizations.insert_one({"_id": org_id, "name": "Cap Firm"})
        await db.subscriptions.insert_one({
            "user_id": uid,
            "organization_id": org_id,
            "plan": "starter",
            "status": "ACTIVE",
            "explicit_plan": True,
            "history": [],
        })
        # Starter seats = 3
        for _ in range(3):
            await db.memberships.insert_one({
                "organization_id": org_id,
                "user_id": ObjectId(),
                "role": "accountant",
                "active": True,
            })
        with pytest.raises(HTTPException) as exc:
            await C.check_limit(db, uid, "seats", organization_id=org_id)
        assert exc.value.status_code == 403
        assert exc.value.detail["error"] == "plan_limit_reached"
        assert exc.value.detail["limit"] == "seats"

        # Starter clients = 25
        await db.clients.insert_many([
            {"user_id": uid, "organization_id": org_id, "name": f"Client {i}"}
            for i in range(25)
        ])
        with pytest.raises(HTTPException) as exc_c:
            await C.check_limit(db, uid, "clients", organization_id=org_id)
        assert exc_c.value.status_code == 403
        assert exc_c.value.detail["limit"] == "clients"

    asyncio.run(_run())


# ---------------- 4. Billing API Lifecycle (Upgrade, Non-Destructive Downgrade, Renew, Invoices) ----------------

def test_billing_api_upgrade_downgrade_renew_and_invoices(monkeypatch):
    from app import commerce_api

    db = _mock_db()
    user = _make_user()

    async def _fake_get_db():
        return db

    monkeypatch.setattr(commerce_api, "get_database", _fake_get_db)
    # Also patch audit.log_event's database lookup
    from app import database as db_mod
    monkeypatch.setattr(db_mod, "get_database", _fake_get_db)

    app = FastAPI()
    app.include_router(commerce_api.router, prefix="/api")

    @app.get("/api/test-notices-gate")
    async def _gated(_gate=Depends(C.require_plan_feature("notices"))):
        return {"ok": True}

    app.dependency_overrides[get_current_active_user] = lambda: user
    client = TestClient(app)

    # 1. Free user cannot access Professional 'notices' route
    assert client.get("/api/test-notices-gate").status_code == 403

    # 2. Card fields rejected on upgrade
    bad = client.post("/api/billing/upgrade", json={
        "plan": "professional",
        "card_number": "4111111111111111",
        "cvv": "999",
    })
    assert bad.status_code == 422

    # 3. Upgrade to Professional with inter-state GSTIN -> issues IGST invoice
    up = client.post("/api/billing/upgrade", json={
        "plan": "professional",
        "billing_cycle": "monthly",
        "provider": "mock_gateway",
        "customer_gstin": "27ABCDE1234F1Z5",
    })
    assert up.status_code == 200, up.text
    up_data = up.json()
    assert up_data["plan"] == "professional"
    assert up_data["invoice"]["sac_code"] == "998314"
    assert up_data["invoice"]["inter_state"] is True
    assert up_data["invoice"]["igst_paise"] > 0
    assert up_data["invoice"]["cgst_paise"] == 0

    # Now Professional 'notices' route is unlocked
    assert client.get("/api/test-notices-gate").status_code == 200

    # 4. Seed 30 clients (exceeds Starter limit of 25) and downgrade immediately
    async def _seed_clients():
        await db.clients.insert_many([{"user_id": user.id, "name": f"C{i}"} for i in range(30)])
    asyncio.run(_seed_clients())

    dg = client.post("/api/billing/downgrade", json={"plan": "starter", "effective": "immediate"})
    assert dg.status_code == 200, dg.text
    dg_data = dg.json()
    assert dg_data["plan"] == "starter"
    assert dg_data["data_preserved"] is True
    assert any("clients: 30" in w for w in dg_data["over_limit_warnings"])
    # Existing 30 clients MUST NOT be deleted
    assert asyncio.run(db.clients.count_documents({"user_id": user.id})) == 30
    # Professional route now gated again
    assert client.get("/api/test-notices-gate").status_code == 403

    # 5. Renew issues second sequential GST invoice
    rn = client.post("/api/billing/renew", json={
        "billing_cycle": "annual",
        "provider": "mock_gateway",
        "customer_gstin": "29ABCDE1234F1Z5",
    })
    assert rn.status_code == 200, rn.text
    rn_inv = rn.json()["invoice"]
    assert rn_inv["inter_state"] is False
    assert rn_inv["cgst_paise"] > 0 and rn_inv["sgst_paise"] > 0
    assert rn_inv["invoice_number"].endswith("-0002")

    invs = client.get("/api/billing/invoices").json()["invoices"]
    assert len(invs) == 2

    # Audit events logged
    audits = asyncio.run(db.audit_events.find({"user_id": user.id}).to_list(None))
    actions = {a["action"] for a in audits}
    assert {"BILLING_PLAN_CHANGED", "BILLING_INVOICE_ISSUED", "BILLING_RENEWED"} <= actions


# ---------------- 5. Two-Mode Invoicing Isolation ----------------

def test_invoicing_two_mode_isolation():
    # client_business mode generates COA journals
    cb = INV.build_invoice_payload(
        mode="client_business",
        items=[{"qty": 1, "rate": 1000, "gst_rate": 18}],
        fy="2024-25",
    )
    assert cb["number"].startswith("INV-2024-25-")
    assert cb["grand_total"] == 1180.0
    cb_journals = INV.invoice_journals(cb)
    assert cb_journals is not None and any(j["account_code"] == "1100" for j in cb_journals)

    # practice_fee mode uses SAC 9982, PI prefix, and NEVER touches client COA
    pf = INV.build_invoice_payload(
        mode="practice_fee",
        amount=10000,
        gst_rate=18,
        inter_state=False,
        fy="2024-25",
    )
    assert pf["invoice_number"].startswith("PI-2024-25-")
    assert pf["sac_code"] == "9982"
    assert pf["cgst"] == 900.0 and pf["sgst"] == 900.0 and pf["igst"] == 0.0
    assert pf["total_amount"] == 11800.0
    assert INV.invoice_journals(pf) is None
    assert INV.invoice_journals({"sac_code": "9982", "invoice_number": "PI-01", "grand_total": 11800}) is None

    # Practice fee payment application
    pf1 = INV.apply_payment(pf, 5000, mode="practice_fee")
    assert pf1["status"] == "PARTIAL" and pf1["paid_amount"] == 5000.0 and pf1["balance"] == 6800.0
    pf2 = INV.apply_payment(pf1, 6800, mode="practice_fee")
    assert pf2["status"] == "PAID" and pf2["balance"] == 0.0


def test_allocate_invoice_number_sequential():
    async def _run():
        db = _mock_db()
        n1, s1 = await INV.allocate_invoice_number(db, "firm1", "client1", "PI", "2024-25")
        n2, s2 = await INV.allocate_invoice_number(db, "firm1", "client1", "PI", "2024-25")
        n3, s3 = await INV.allocate_invoice_number(db, "firm1", "client2", "INV", "2024-25")
        assert (n1, s1) == ("PI-2024-25-0001", 1)
        assert (n2, s2) == ("PI-2024-25-0002", 2)
        assert (n3, s3) == ("INV-2024-25-0001", 1)

    asyncio.run(_run())


# ---------------- 6. Practice Mixed-Schema Adapters & Attention Center ----------------

def test_practice_mixed_schema_and_attention_center():
    # Legacy saas_api.py records mixed with Professional practice_api.py records
    clients = [
        {"_id": "c_leg", "name": "Legacy Traders", "contact": "9999", "business": "Retail"},
        {"id": "c_pro", "name": "Pro Corp", "status": "active"},
    ]
    tasks = [
        # Legacy task with status='open', no due_date (due=None) -> must not crash or mark overdue
        {"_id": "t_leg1", "title": "Collect data", "client": "Legacy Traders", "due": None, "status": "open"},
        # Legacy overdue task
        {"_id": "t_leg2", "title": "Old return", "client": "Legacy Traders", "due": "2020-01-01", "status": "in_progress"},
        # Professional completed task
        {"id": "t_pro1", "title": "Done task", "client_name": "Pro Corp", "due_date": "2020-01-01", "status": "COMPLETED"},
    ]
    reviews = [
        {"_id": "r_leg", "entity": "Legacy Books", "state": "needs_review"},
        {"id": "r_pro", "title": "Pro Audit", "status": "UNDER_REVIEW"},
    ]
    doc_requests = [
        {"_id": "d_leg", "client": "Legacy Traders", "items": ["Bank"], "status": "requested"},
    ]
    old_75 = (datetime.now(timezone.utc) - timedelta(days=75)).isoformat()
    old_100 = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
    fee_invoices = [
        {"total_amount": 10000, "paid_amount": 0, "invoice_date": old_75},   # 61_90 bucket
        {"total_amount": 20000, "paid_amount": 0, "invoice_date": old_100},  # 90_plus bucket
    ]

    att = P.practice_attention_center(clients, tasks, reviews, doc_requests, fee_invoices)
    kpis = att["practice_kpis"]
    assert kpis["total_clients"] == 2
    assert kpis["active_clients"] == 2
    assert kpis["open_tasks"] == 2
    assert kpis["overdue_tasks"] == 1
    assert kpis["pending_reviews"] == 2
    assert kpis["pending_documents"] == 1
    assert kpis["total_outstanding"] == 30000.0
    # Overdue fees alert includes 61_90 + 90_plus = 30,000.00 (no '60_plus' KeyError!)
    fee_alerts = [u for u in att["urgent_items"] if u["type"] == "OVERDUE_FEES"]
    assert len(fee_alerts) == 1 and "30,000.00" in fee_alerts[0]["title"]


# ---------------- 7. Database Indexes, Config, Flags, Integrations ----------------

def test_database_create_indexes_and_config_contracts():
    db = _mock_db()
    asyncio.run(create_indexes(db))

    # Verify key new collections have indexes created
    for coll_name in (
        "notices",
        "notice_activities",
        "tally_jobs",
        "migration_jobs",
        "compliance_rules",
        "communication_logs",
        "communication_preferences",
        "statutory_exports",
        "dsc_vault",
        "mca_entities",
        "mca_filings",
        "advance_tax_schedules",
        "doc_extractions",
        "engagement_letters",
        "portal_comments",
        "billing_invoices",
        "branches",
        "client_assignments",
        "engagement_assignments",
        "access_logs",
        "api_keys",
        "webhooks",
    ):
        idx = asyncio.run(db[coll_name].index_information())
        assert len(idx) >= 2, f"Expected indexes on {coll_name}, got {idx}"

    # Config defaults
    assert settings.DEFAULT_EMAIL_PROVIDER == "mock_email"
    assert settings.DEFAULT_WHATSAPP_PROVIDER == "mock_whatsapp"
    assert settings.DEFAULT_PAYMENT_GATEWAY == "mock_gateway"
    assert settings.ALLOW_DEMO_AUTO_REGISTER is False
    assert hasattr(settings, "VAULT_ENCRYPTION_KEY")

    # Feature flags & integrations honesty preserved
    assert FF.is_enabled("FEATURE_POS") is True
    assert FF.is_enabled("FEATURE_INVENTORY") is True
    assert FF.is_enabled("FEATURE_NOTICE_MANAGEMENT") is False
    st = {i["key"]: i["status"] for i in INT.integration_status()}
    assert st["tally"] == "not_available"
    assert st["tally_xml_roundtrip"] == "available"
    assert st["mock_email"] == "available"
    assert st["mock_whatsapp"] == "available"
    assert st["mock_payment_gateway"] == "available"
