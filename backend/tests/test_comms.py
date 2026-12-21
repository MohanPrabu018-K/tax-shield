"""Offline unit & API integration tests for M5a Client Communication & Notification Engine.

Runs 100% offline using FastAPI TestClient + mongomock_motor.
Covers:
- Reusable templates across all 5 required categories
- MockEmailProvider & MockWhatsAppProvider deterministic delivery (zero external calls)
- Recipient format validation (422)
- Consent & opt-out enforcement (`db.communication_preferences`, `OPTED_OUT` logs)
- Deterministic failure (`fail+` email / `whatsapp:+910000000000`) -> retry workflow
- Notice reminder dispatch integration with `app.notices.get_upcoming_notice_reminders`
- Log filtering by client, channel, and status
- Client ACL, RBAC permissions (`comms:send`), cross-tenant isolation, Starter plan gating (403)
- Immutable `audit_events` logging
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import comms as C
from app import comms_api
from app import database as db_mod
from app import rbac as rbac_mod
from app.auth import get_current_active_user
from app.models import UserInDB


def _mock_db():
    client = AsyncMongoMockClient()
    return client["tax_shield_comms_test"]


def _make_user(email: str, name: str) -> UserInDB:
    u = UserInDB(
        email=email,
        name=name,
        is_active=True,
        financial_year="2024-25",
        hashed_password="x",
    )
    u.id = ObjectId()
    return u


def _build_test_env(monkeypatch):
    db = _mock_db()

    async def _fake_get_db():
        return db

    monkeypatch.setattr(db_mod, "get_database", _fake_get_db)
    monkeypatch.setattr(rbac_mod, "get_database", _fake_get_db)
    monkeypatch.setattr(comms_api, "get_database", _fake_get_db)

    current_actor = {"user": None}

    def _override_user():
        return current_actor["user"]

    app = FastAPI()
    app.include_router(comms_api.router)
    app.dependency_overrides[get_current_active_user] = _override_user

    client = TestClient(app)
    return db, client, current_actor


async def _seed_org_and_users(db, *, plan: str = "professional"):
    org_id = ObjectId()
    now = datetime.utcnow()
    await db.organizations.insert_one(
        {
            "_id": org_id,
            "name": "Mehta & Co Chartered Accountants",
            "plan": plan,
            "trial_ends_at": now - timedelta(days=5),
            "created_at": now,
        }
    )

    partner = _make_user("partner@mehtaca.in", "CA Vikram Mehta")
    tax_spec = _make_user("tax@mehtaca.in", "Priya Nair")
    accountant = _make_user("acct@mehtaca.in", "Rohan Das")
    viewer = _make_user("viewer@mehtaca.in", "Audit Observer")
    other_partner = _make_user("other@otherfirm.in", "CA Other Firm")

    await db.users.insert_many(
        [
            {"_id": partner.id, "email": partner.email, "name": partner.name, "is_active": True},
            {"_id": tax_spec.id, "email": tax_spec.email, "name": tax_spec.name, "is_active": True},
            {"_id": accountant.id, "email": accountant.email, "name": accountant.name, "is_active": True},
            {"_id": viewer.id, "email": viewer.email, "name": viewer.name, "is_active": True},
            {"_id": other_partner.id, "email": other_partner.email, "name": other_partner.name, "is_active": True},
        ]
    )

    await db.subscriptions.insert_one(
        {
            "organization_id": org_id,
            "user_id": partner.id,
            "plan": plan,
            "status": "ACTIVE",
            "explicit_plan": True,
            "history": [{"at": now, "event": "upgraded", "plan": plan}],
        }
    )

    await db.memberships.insert_many(
        [
            {"organization_id": org_id, "user_id": partner.id, "role": "partner", "active": True},
            {"organization_id": org_id, "user_id": tax_spec.id, "role": "tax_specialist", "active": True},
            {"organization_id": org_id, "user_id": accountant.id, "role": "accountant", "active": True},
            {"organization_id": org_id, "user_id": viewer.id, "role": "viewer", "active": True},
        ]
    )

    client_a_id = ObjectId()
    client_b_id = ObjectId()
    await db.clients.insert_many(
        [
            {
                "_id": client_a_id,
                "organization_id": org_id,
                "user_id": partner.id,
                "name": "Apex Precision Pvt Ltd",
                "pan": "AABCA1234F",
                "email": "cfo@apexpres.in",
                "phone": "+919820011223",
            },
            {
                "_id": client_b_id,
                "organization_id": org_id,
                "user_id": partner.id,
                "name": "Zenith Retail LLP",
                "pan": "AABCZ5678K",
                "email": "accounts@zenith.in",
                "phone": "+919820099887",
            },
        ]
    )

    # Assign tax_spec, accountant, and viewer ONLY to client_a
    await db.client_assignments.insert_many(
        [
            {"organization_id": org_id, "client_id": str(client_a_id), "user_id": tax_spec.id},
            {"organization_id": org_id, "client_id": str(client_a_id), "user_id": accountant.id},
            {"organization_id": org_id, "client_id": str(client_a_id), "user_id": viewer.id},
        ]
    )

    # Other firm
    other_org_id = ObjectId()
    await db.organizations.insert_one(
        {
            "_id": other_org_id,
            "name": "Other Firm",
            "plan": "professional",
            "trial_ends_at": now + timedelta(days=10),
        }
    )
    await db.memberships.insert_one(
        {"organization_id": other_org_id, "user_id": other_partner.id, "role": "firm_owner", "active": True}
    )

    return {
        "org_id": org_id,
        "other_org_id": other_org_id,
        "partner": partner,
        "tax_spec": tax_spec,
        "accountant": accountant,
        "viewer": viewer,
        "other_partner": other_partner,
        "client_a_id": str(client_a_id),
        "client_b_id": str(client_b_id),
    }


def test_templates_and_mock_delivery_all_categories(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))
    actor["user"] = ctx["partner"]

    tpl_res = client.get("/api/practice/comms/templates")
    assert tpl_res.status_code == 200
    tpl_body = tpl_res.json()
    assert "Mock Email & WhatsApp Providers Active" in tpl_body["banner"]
    keys = {t["key"] for t in tpl_body["templates"]}
    assert keys == {
        "DOC_REQUEST_REMINDER",
        "COMPLIANCE_DEADLINE_REMINDER",
        "PAYMENT_DUE_REMINDER",
        "TASK_FOLLOWUP_REMINDER",
        "NOTICE_DEADLINE_REMINDER",
    }

    # Send Mock Email across templates
    res_email = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "email",
            "template_key": "DOC_REQUEST_REMINDER",
            "context": {
                "document_list": "Form 16 & Bank Statements",
                "due_date": "2026-06-30",
            },
        },
    )
    assert res_email.status_code == 201
    email_log = res_email.json()
    assert email_log["provider"] == "mock_email"
    assert email_log["status"] == "SENT_MOCK"
    assert email_log["consent_verified"] is True
    assert email_log["attempts"] == 1
    assert email_log["mock"] is True
    assert email_log["recipient"] == "cfo@apexpres.in"
    assert "Form 16 & Bank Statements" in email_log["body"]

    # Send Mock WhatsApp
    res_wa = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "whatsapp",
            "template_key": "PAYMENT_DUE_REMINDER",
            "context": {
                "invoice_number": "PI-2026-0042",
                "amount_due": "INR 25,000",
                "due_date": "2026-07-05",
            },
        },
    )
    assert res_wa.status_code == 201
    wa_log = res_wa.json()
    assert wa_log["provider"] == "mock_whatsapp"
    assert wa_log["status"] == "SENT_MOCK"
    assert wa_log["recipient"] == "whatsapp:+919820011223"
    assert "PI-2026-0042" in wa_log["body"]

    # Invalid recipient format -> 422
    bad_email = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "email",
            "recipient": "not-an-email",
            "body": "Hello",
        },
    )
    assert bad_email.status_code == 422

    bad_wa = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "whatsapp",
            "recipient": "abc123",
            "body": "Hello",
        },
    )
    assert bad_wa.status_code == 422

    # Audit events recorded
    audits = asyncio.run(db.audit_events.find({"action": "COMMS_SENT"}).to_list(None))
    assert len(audits) == 2


def test_consent_and_opt_out_enforcement(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))
    actor["user"] = ctx["partner"]

    # Default preferences
    pref_get = client.get(f"/api/practice/comms/preferences/{ctx['client_a_id']}")
    assert pref_get.status_code == 200
    assert pref_get.json()["email_opt_in"] is True
    assert pref_get.json()["whatsapp_opt_in"] is True

    # Opt client A out of WhatsApp
    pref_put = client.put(
        f"/api/practice/comms/preferences/{ctx['client_a_id']}",
        json={"whatsapp_opt_in": False},
    )
    assert pref_put.status_code == 200
    assert pref_put.json()["whatsapp_opt_in"] is False
    assert "whatsapp" in pref_put.json()["opted_out_channels"]

    # Sending WhatsApp now records OPTED_OUT with consent_verified=False
    wa_blocked = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "whatsapp",
            "template_key": "TASK_FOLLOWUP_REMINDER",
            "context": {"task_title": "GST 3B Signoff", "due_date": "2026-07-10"},
        },
    )
    assert wa_blocked.status_code == 201
    blocked_doc = wa_blocked.json()
    assert blocked_doc["status"] == "OPTED_OUT"
    assert blocked_doc["consent_verified"] is False
    assert blocked_doc["attempts"] == 0

    # Email still works while WhatsApp is opted out
    email_ok = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "email",
            "template_key": "COMPLIANCE_DEADLINE_REMINDER",
            "context": {"compliance_type": "GSTR-3B", "tax_period": "Jun 2026", "due_date": "2026-07-20"},
        },
    )
    assert email_ok.status_code == 201
    assert email_ok.json()["status"] == "SENT_MOCK"

    # Re-enable WhatsApp opt-in and verify delivery resumes
    pref_re_in = client.put(
        f"/api/practice/comms/preferences/{ctx['client_a_id']}",
        json={"whatsapp_opt_in": True},
    )
    assert pref_re_in.status_code == 200
    assert pref_re_in.json()["whatsapp_opt_in"] is True

    wa_ok = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "whatsapp",
            "body": "Follow-up message after re-consent",
        },
    )
    assert wa_ok.status_code == 201
    assert wa_ok.json()["status"] == "SENT_MOCK"

    # Audit events
    pref_audits = asyncio.run(db.audit_events.find({"action": "COMMS_PREFERENCES_UPDATED"}).to_list(None))
    opt_audits = asyncio.run(db.audit_events.find({"action": "COMMS_OPTED_OUT"}).to_list(None))
    assert len(pref_audits) == 2
    assert len(opt_audits) == 1


def test_deterministic_failure_and_retry_flow(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))
    actor["user"] = ctx["partner"]

    # 1. Email fail+ deterministic failure -> retry same recipient -> retry fixed recipient
    fail_email = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "email",
            "recipient": "fail+cfo@apexpres.in",
            "template_key": "DOC_REQUEST_REMINDER",
            "context": {"document_list": "Trial Balance", "due_date": "2026-07-01"},
        },
    )
    assert fail_email.status_code == 201
    log_e = fail_email.json()
    assert log_e["status"] == "FAILED"
    assert log_e["attempts"] == 1

    # Retry with same fail+ recipient -> attempts=2, still FAILED
    retry_same = client.post(f"/api/practice/comms/logs/{log_e['id']}/retry", json={})
    assert retry_same.status_code == 200
    assert retry_same.json()["status"] == "FAILED"
    assert retry_same.json()["attempts"] == 2

    # Retry with fixed override_recipient -> attempts=3, SENT_MOCK
    retry_fixed = client.post(
        f"/api/practice/comms/logs/{log_e['id']}/retry",
        json={"override_recipient": "cfo@apexpres.in"},
    )
    assert retry_fixed.status_code == 200
    assert retry_fixed.json()["status"] == "SENT_MOCK"
    assert retry_fixed.json()["attempts"] == 3
    assert retry_fixed.json()["recipient"] == "cfo@apexpres.in"

    # Retrying an already SENT_MOCK log -> 422
    retry_again = client.post(f"/api/practice/comms/logs/{log_e['id']}/retry", json={})
    assert retry_again.status_code == 422

    # 2. WhatsApp whatsapp:+910000000000 deterministic failure -> retry fixed
    fail_wa = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_a_id"],
            "channel": "whatsapp",
            "recipient": "whatsapp:+910000000000",
            "body": "Test failure WhatsApp",
        },
    )
    assert fail_wa.status_code == 201
    log_w = fail_wa.json()
    assert log_w["status"] == "FAILED"
    assert log_w["attempts"] == 1

    retry_wa = client.post(
        f"/api/practice/comms/logs/{log_w['id']}/retry",
        json={"override_recipient": "whatsapp:+919820011223"},
    )
    assert retry_wa.status_code == 200
    assert retry_wa.json()["status"] == "SENT_MOCK"
    assert retry_wa.json()["attempts"] == 2

    retry_audits = asyncio.run(db.audit_events.find({"action": "COMMS_RETRIED"}).to_list(None))
    assert len(retry_audits) == 3


def test_notice_reminders_dispatch_and_log_filters(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))
    actor["user"] = ctx["partner"]

    today = date.today()
    asyncio.run(
        db.notices.insert_many(
            [
                {
                    "_id": ObjectId(),
                    "organization_id": ctx["org_id"],
                    "client_id": ctx["client_a_id"],
                    "domain": "INCOME_TAX",
                    "section": "143(2)",
                    "reference_number": "ITBA-UPCOMING-01",
                    "issuing_authority": "NFAC",
                    "status": "UNDER_REVIEW",
                    "reply_deadline": (today + timedelta(days=3)).isoformat(),
                },
                {
                    "_id": ObjectId(),
                    "organization_id": ctx["org_id"],
                    "client_id": ctx["client_b_id"],
                    "domain": "GST",
                    "section": "DRC-01",
                    "reference_number": "GST-OVERDUE-02",
                    "issuing_authority": "CGST",
                    "status": "NEW",
                    "reply_deadline": (today - timedelta(days=2)).isoformat(),
                },
                {
                    "_id": ObjectId(),
                    "organization_id": ctx["org_id"],
                    "client_id": ctx["client_a_id"],
                    "domain": "TDS",
                    "section": "201(1)",
                    "reference_number": "TDS-CLOSED-03",
                    "issuing_authority": "TRACES",
                    "status": "CLOSED",
                    "reply_deadline": (today + timedelta(days=2)).isoformat(),
                },
            ]
        )
    )

    # Opt Client B out of email so dispatch logs 1 SENT_MOCK and 1 OPTED_OUT
    client.put(f"/api/practice/comms/preferences/{ctx['client_b_id']}", json={"email_opt_in": False})

    disp = client.post(
        "/api/practice/comms/dispatch-notice-reminders",
        json={"within_days": 7, "channel": "email"},
    )
    assert disp.status_code == 200
    body = disp.json()
    assert body["total_reminders"] == 2  # CLOSED notice excluded
    assert body["dispatched_count"] == 2
    assert body["sent_count"] == 1
    assert body["opted_out_count"] == 1
    assert all(l["template_key"] == "NOTICE_DEADLINE_REMINDER" for l in body["logs"])
    assert all(l["related_entity"]["type"] == "notice" for l in body["logs"])

    # Log filters: by client_id, channel, status
    logs_a = client.get(f"/api/practice/comms/logs?client_id={ctx['client_a_id']}&channel=email&status=SENT_MOCK")
    assert logs_a.status_code == 200
    assert len(logs_a.json()) == 1
    assert logs_a.json()[0]["related_entity"]["reference_number"] == "ITBA-UPCOMING-01"

    logs_opted = client.get("/api/practice/comms/logs?status=OPTED_OUT")
    assert logs_opted.status_code == 200
    assert len(logs_opted.json()) == 1
    assert logs_opted.json()[0]["client_id"] == ctx["client_b_id"]

    disp_audits = asyncio.run(
        db.audit_events.find({"action": "COMMS_NOTICE_REMINDERS_DISPATCHED"}).to_list(None)
    )
    assert len(disp_audits) == 1


def test_rbac_client_acl_cross_tenant_and_plan_gating(monkeypatch):
    # 1. Starter plan gating -> 403 feature_not_entitled
    db_s, client_s, actor_s = _build_test_env(monkeypatch)
    ctx_s = asyncio.run(_seed_org_and_users(db_s, plan="starter"))
    actor_s["user"] = ctx_s["partner"]

    starter_res = client_s.get("/api/practice/comms/templates")
    assert starter_res.status_code == 403
    assert starter_res.json()["detail"]["error"] == "feature_not_entitled"
    assert starter_res.json()["detail"]["feature"] == "notifications"

    # 2. Professional plan: Client ACL, RBAC permissions, and Cross-Tenant isolation
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))

    # Seed a log for Client B
    actor["user"] = ctx["partner"]
    b_log = client.post(
        "/api/practice/comms/send",
        json={
            "client_id": ctx["client_b_id"],
            "channel": "email",
            "recipient": "fail+zenith@zenith.in",
            "body": "Zenith reminder",
        },
    ).json()

    # tax_spec is assigned ONLY to Client A -> 403 on Client B send, logs, prefs, retry
    actor["user"] = ctx["tax_spec"]
    assert (
        client.post(
            "/api/practice/comms/send",
            json={"client_id": ctx["client_b_id"], "channel": "email", "body": "Blocked"},
        ).status_code
        == 403
    )
    assert client.get(f"/api/practice/comms/logs?client_id={ctx['client_b_id']}").status_code == 403
    assert client.get(f"/api/practice/comms/preferences/{ctx['client_b_id']}").status_code == 403
    assert client.post(f"/api/practice/comms/logs/{b_log['id']}/retry", json={}).status_code == 403

    # Accountant & Viewer lack comms:send permission -> 403 on send & preference updates
    for non_sender in (ctx["accountant"], ctx["viewer"]):
        actor["user"] = non_sender
        assert (
            client.post(
                "/api/practice/comms/send",
                json={"client_id": ctx["client_a_id"], "channel": "email", "body": "Blocked"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/practice/comms/preferences/{ctx['client_a_id']}",
                json={"email_opt_in": False},
            ).status_code
            == 403
        )

    # Cross-tenant Firm B partner -> 403 on Firm A client/logs/preferences/retry
    actor["user"] = ctx["other_partner"]
    assert (
        client.post(
            "/api/practice/comms/send",
            json={"client_id": ctx["client_a_id"], "channel": "email", "body": "Cross-tenant"},
        ).status_code
        == 403
    )
    assert client.get(f"/api/practice/comms/logs?client_id={ctx['client_a_id']}").status_code == 403
    assert client.get(f"/api/practice/comms/preferences/{ctx['client_a_id']}").status_code == 403
    assert client.post(f"/api/practice/comms/logs/{b_log['id']}/retry", json={}).status_code == 403
    assert client.get("/api/practice/comms/logs").json() == []
