"""Offline unit & API integration tests for M3a Notice & Litigation Management.

Runs 100% offline using FastAPI TestClient + mongomock_motor.
Covers:
- Full notice lifecycle (NEW -> DRAFT_READY -> PENDING_APPROVAL -> APPROVED_TO_SUBMIT -> SUBMITTED_RECORDED -> HEARING_SCHEDULED -> CLOSED)
- Manual-only submission disclaimer (never auto-submits to portals)
- SQC-1 self-approval rejection (403)
- Non-approver role rejection (403)
- Blocking final response recording prior to approval (422)
- Draft revision invalidating stale approval
- Dedicated dashboard buckets (new, upcoming deadlines, overdue, hearings, pending reviews, closed)
- Activity trail (notice_activities) & audit trail (audit_events)
- Client-level ACL, cross-tenant isolation, and SaaS plan gating (notices feature)
- get_upcoming_notice_reminders(db, org_id, within_days) hook for M5 comms
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sys

from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import database as db_mod
from app import notices as N
from app import notices_api
from app import rbac as rbac_mod
from app.auth import get_current_active_user
from app.models import UserInDB


def _mock_db():
    client = AsyncMongoMockClient()
    return client["tax_shield_notices_test"]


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
    monkeypatch.setattr(notices_api, "get_database", _fake_get_db)

    current_actor = {"user": None}

    def _override_user():
        return current_actor["user"]

    app = FastAPI()
    app.include_router(notices_api.router)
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
            "trial_ends_at": now - timedelta(days=5),  # force explicit plan evaluation
            "created_at": now,
        }
    )

    partner = _make_user("partner@mehtaca.in", "CA Vikram Mehta")
    tax_spec = _make_user("tax@mehtaca.in", "Priya Nair")
    accountant = _make_user("acct@mehtaca.in", "Rohan Das")
    other_partner = _make_user("other@otherfirm.in", "CA Other Firm")

    await db.users.insert_many(
        [
            {"_id": partner.id, "email": partner.email, "name": partner.name, "is_active": True},
            {"_id": tax_spec.id, "email": tax_spec.email, "name": tax_spec.name, "is_active": True},
            {"_id": accountant.id, "email": accountant.email, "name": accountant.name, "is_active": True},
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

    # Assign tax_spec and accountant ONLY to client_a (not client_b)
    await db.client_assignments.insert_many(
        [
            {"organization_id": org_id, "client_id": str(client_a_id), "user_id": tax_spec.id},
            {"organization_id": org_id, "client_id": str(client_a_id), "user_id": accountant.id},
        ]
    )

    # Other firm setup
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
        "partner": partner,
        "tax_spec": tax_spec,
        "accountant": accountant,
        "other_partner": other_partner,
        "client_a_id": str(client_a_id),
        "client_b_id": str(client_b_id),
    }


# ---------------- 1. Full Notice Lifecycle & Governance Gates ----------------

def test_notice_full_lifecycle_and_governance(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))

    today = date.today()
    deadline = (today + timedelta(days=5)).isoformat()
    hearing = (today + timedelta(days=12)).isoformat()

    # Tax specialist creates notice for assigned Client A
    actor["user"] = ctx["tax_spec"]
    create_res = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_a_id"],
            "domain": "INCOME_TAX",
            "section": "143(2)",
            "reference_number": "ITBA/AST/S/143(2)/2024-25/100998",
            "issuing_authority": "NFAC Delhi",
            "assessment_year": "2024-25",
            "subject": "Scrutiny notice on capital gains computation",
            "issue_date": (today - timedelta(days=3)).isoformat(),
            "receipt_date": (today - timedelta(days=2)).isoformat(),
            "reply_deadline": deadline,
            "next_hearing_date": hearing,
            "assigned_to": "Priya Nair",
            "reviewer_id": "CA Vikram Mehta",
            "supporting_doc_ids": ["doc_ais_01", "doc_cg_02"],
        },
    )
    assert create_res.status_code == 201, create_res.text
    notice = create_res.json()
    nid = notice["id"]
    assert notice["status"] == "NEW"
    assert notice["domain"] == "INCOME_TAX"
    assert notice["client_name"] == "Apex Precision Pvt Ltd"
    assert notice["draft_version"] == 0

    # Cannot record final response BEFORE approval (422)
    premature_rec = client.post(
        f"/api/practice/notices/{nid}/record-response",
        json={"final_response_ref": "ACK-PREMATURE-001"},
    )
    assert premature_rec.status_code == 422

    # Move to UNDER_REVIEW and add internal comment
    upd_res = client.patch(f"/api/practice/notices/{nid}", json={"status": "UNDER_REVIEW"})
    assert upd_res.status_code == 200
    assert upd_res.json()["status"] == "UNDER_REVIEW"

    cmt_res = client.post(
        f"/api/practice/notices/{nid}/comments",
        json={"body": "Verified indexed cost of acquisition working with client CFO."},
    )
    assert cmt_res.status_code == 200
    assert cmt_res.json()["author_name"] == "Priya Nair"

    # Save draft reply (v1 -> DRAFT_READY) then submit for approval (v2 -> PENDING_APPROVAL)
    draft_v1 = client.post(
        f"/api/practice/notices/{nid}/draft",
        json={"draft_reply": "Initial draft submission u/s 143(2) with computation sheet."},
    )
    assert draft_v1.status_code == 200
    assert draft_v1.json()["draft_version"] == 1
    assert draft_v1.json()["status"] == "DRAFT_READY"

    draft_v2 = client.post(
        f"/api/practice/notices/{nid}/draft",
        json={
            "draft_reply": "Finalised reply u/s 143(2) enclosing AIS reconciliation and Form 26AS.",
            "submit_for_approval": True,
        },
    )
    assert draft_v2.status_code == 200
    assert draft_v2.json()["draft_version"] == 2
    assert draft_v2.json()["status"] == "PENDING_APPROVAL"

    # Non-approver (tax_specialist / accountant) CANNOT approve (403)
    non_approver_res = client.post(f"/api/practice/notices/{nid}/approve", json={"notes": "Trying self"})
    assert non_approver_res.status_code == 403

    actor["user"] = ctx["accountant"]
    acct_approve = client.post(f"/api/practice/notices/{nid}/approve", json={"notes": "Accountant approve"})
    assert acct_approve.status_code == 403
    acct_patch_approve = client.patch(
        f"/api/practice/notices/{nid}",
        json={"status": "APPROVED_TO_SUBMIT"},
    )
    assert acct_patch_approve.status_code == 403

    # Cannot PATCH directly to SUBMITTED_RECORDED before approval (422)
    actor["user"] = ctx["tax_spec"]
    patch_submit_early = client.patch(
        f"/api/practice/notices/{nid}",
        json={"status": "SUBMITTED_RECORDED", "final_response_ref": "ACK-EARLY"},
    )
    assert patch_submit_early.status_code == 422

    # Independent Partner approves draft reply
    actor["user"] = ctx["partner"]
    approve_res = client.post(
        f"/api/practice/notices/{nid}/approve",
        json={"notes": "Reviewed computation and legal citations. Cleared for manual e-Filing upload."},
    )
    assert approve_res.status_code == 200
    approved = approve_res.json()
    assert approved["status"] == "APPROVED_TO_SUBMIT"
    assert approved["approved_by"] == str(ctx["partner"].id)
    assert approved["approved_at"] is not None

    # Tax specialist records manual portal response reference
    actor["user"] = ctx["tax_spec"]
    rec_res = client.post(
        f"/api/practice/notices/{nid}/record-response",
        json={
            "final_response_ref": "ITBA-ACK-99887766",
            "submitted_at": today.isoformat(),
        },
    )
    assert rec_res.status_code == 200
    recorded = rec_res.json()
    assert recorded["status"] == "SUBMITTED_RECORDED"
    assert recorded["final_response_ref"] == "ITBA-ACK-99887766"
    assert recorded["submission_mode"] == "MANUAL_PRACTITIONER_RECORDED"
    assert "recorded manually by the practitioner" in recorded["submission_disclaimer"].lower()
    assert "never auto-submits" in recorded["submission_disclaimer"].lower()

    # Transition to HEARING_SCHEDULED then CLOSED
    h_res = client.patch(f"/api/practice/notices/{nid}", json={"status": "HEARING_SCHEDULED"})
    assert h_res.status_code == 200 and h_res.json()["status"] == "HEARING_SCHEDULED"

    c_res = client.patch(f"/api/practice/notices/{nid}", json={"status": "CLOSED"})
    assert c_res.status_code == 200 and c_res.json()["status"] == "CLOSED"

    # Verify activity trail & audit_events
    acts_res = client.get(f"/api/practice/notices/{nid}/activities")
    assert acts_res.status_code == 200
    actions = [a["action"] for a in acts_res.json()]
    for expected in ("NOTICE_CREATED", "COMMENT_ADDED", "DRAFT_SAVED", "DRAFT_APPROVED", "RESPONSE_RECORDED"):
        assert expected in actions

    async def _check_audits():
        events = await db.audit_events.find({"object": f"notice:{nid}"}).to_list(None)
        ev_actions = {e["action"] for e in events}
        assert {"NOTICE_CREATED", "NOTICE_DRAFT_APPROVED", "NOTICE_STATUS_CHANGED"} <= ev_actions

    asyncio.run(_check_audits())


# ---------------- 2. SQC-1 Self-Approval Rejection & Draft Re-edit Invalidation ----------------

def test_self_approval_rejected_even_for_partner(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))

    # Partner creates notice AND drafts reply themselves
    actor["user"] = ctx["partner"]
    n_res = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_a_id"],
            "domain": "GST",
            "reference_number": "GST/DRC-01/2024/55",
            "issuing_authority": "CGST Division IV",
            "section": "73",
        },
    )
    assert n_res.status_code == 201
    nid = n_res.json()["id"]

    d_res = client.post(
        f"/api/practice/notices/{nid}/draft",
        json={"draft_reply": "Partner drafted GST DRC-01 reply.", "submit_for_approval": True},
    )
    assert d_res.status_code == 200

    # Same partner attempts to self-approve -> 403 SQC-1 violation
    self_app = client.post(f"/api/practice/notices/{nid}/approve", json={"notes": "Self-approve"})
    assert self_app.status_code == 403
    assert "SQC-1" in str(self_app.json())

    # Same partner attempts to bypass via PATCH -> 403
    self_patch = client.patch(f"/api/practice/notices/{nid}", json={"status": "APPROVED_TO_SUBMIT"})
    assert self_patch.status_code == 403


def test_editing_draft_after_approval_invalidates_approval(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))

    actor["user"] = ctx["tax_spec"]
    nid = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_a_id"],
            "domain": "TDS",
            "reference_number": "TRACES/201/2024/88",
            "issuing_authority": "CPC TDS",
        },
    ).json()["id"]

    client.post(
        f"/api/practice/notices/{nid}/draft",
        json={"draft_reply": "Approved draft v1", "submit_for_approval": True},
    )

    actor["user"] = ctx["partner"]
    assert client.post(f"/api/practice/notices/{nid}/approve", json={}).status_code == 200

    # Preparer modifies the draft -> stale approval must be cleared
    actor["user"] = ctx["tax_spec"]
    edited = client.post(
        f"/api/practice/notices/{nid}/draft",
        json={"draft_reply": "Unreviewed modified draft v2"},
    )
    assert edited.status_code == 200
    assert edited.json()["approved_by"] is None
    assert edited.json()["status"] == "DRAFT_READY"

    # Cannot record response on unreviewed v2 (422)
    rec = client.post(
        f"/api/practice/notices/{nid}/record-response",
        json={"final_response_ref": "TRACES-ACK-01"},
    )
    assert rec.status_code == 422


# ---------------- 3. RBAC Client ACL, Cross-Tenant Isolation & Plan Gating ----------------

def test_client_acl_cross_tenant_and_plan_gating(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))

    # Partner creates notice for Client B (not assigned to tax_spec)
    actor["user"] = ctx["partner"]
    res_b = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_b_id"],
            "domain": "ROC",
            "reference_number": "ROC/MUM/STK/2024/09",
            "issuing_authority": "RoC Mumbai",
        },
    )
    assert res_b.status_code == 201
    nid_b = res_b.json()["id"]

    # Tax specialist assigned only to Client A -> 403 on Client B notice & list filter
    actor["user"] = ctx["tax_spec"]
    assert client.get(f"/api/practice/notices/{nid_b}").status_code == 403
    assert client.get(f"/api/practice/notices?client_id={ctx['client_b_id']}").status_code == 403
    assert client.get("/api/practice/notices").json() == []

    # Other organization user -> 403 cross-tenant
    actor["user"] = ctx["other_partner"]
    assert client.get(f"/api/practice/notices/{nid_b}").status_code == 403

    # Downgrade firm to Starter (does not include 'notices' feature) -> 403 feature_not_entitled
    asyncio.run(
        db.subscriptions.update_one(
            {"organization_id": ctx["org_id"]},
            {"$set": {"plan": "starter", "status": "ACTIVE", "explicit_plan": True}},
        )
    )
    actor["user"] = ctx["partner"]
    gated_res = client.get("/api/practice/notices/dashboard")
    assert gated_res.status_code == 403
    assert gated_res.json()["detail"]["error"] == "feature_not_entitled"


# ---------------- 4. Dashboard Buckets & M5 Reminder Hook ----------------

def test_dashboard_buckets_and_upcoming_reminders(monkeypatch):
    db, client, actor = _build_test_env(monkeypatch)
    ctx = asyncio.run(_seed_org_and_users(db, plan="professional"))

    today = date.today()
    actor["user"] = ctx["partner"]

    # 1. NEW + upcoming deadline (within 3 days) + upcoming hearing (within 6 days)
    n1 = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_a_id"],
            "domain": "GST",
            "reference_number": "GST-NEW-UPCOMING",
            "issuing_authority": "SGST Pune",
            "reply_deadline": (today + timedelta(days=3)).isoformat(),
            "next_hearing_date": (today + timedelta(days=6)).isoformat(),
        },
    ).json()

    # 2. PENDING_APPROVAL + overdue reply (-2 days)
    n2 = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_a_id"],
            "domain": "INCOME_TAX",
            "reference_number": "IT-OVERDUE",
            "issuing_authority": "ITO Ward 4",
            "reply_deadline": (today - timedelta(days=2)).isoformat(),
        },
    ).json()
    client.post(
        f"/api/practice/notices/{n2['id']}/draft",
        json={"draft_reply": "Draft ready for urgent review", "submit_for_approval": True},
    )

    # 3. CLOSED notice (should NOT appear in overdue/upcoming reminders)
    n3 = client.post(
        "/api/practice/notices",
        json={
            "client_id": ctx["client_b_id"],
            "domain": "TDS",
            "reference_number": "TDS-CLOSED",
            "issuing_authority": "CPC TDS",
            "reply_deadline": (today - timedelta(days=10)).isoformat(),
        },
    ).json()
    client.patch(f"/api/practice/notices/{n3['id']}", json={"status": "CLOSED"})

    dash_res = client.get("/api/practice/notices/dashboard")
    assert dash_res.status_code == 200
    dash = dash_res.json()
    assert dash["counts"]["new_notices"] == 1
    assert dash["counts"]["upcoming_deadlines"] == 1
    assert dash["counts"]["overdue_replies"] == 1
    assert dash["counts"]["upcoming_hearings"] == 1
    assert dash["counts"]["pending_internal_reviews"] == 1
    assert dash["counts"]["closed_matters"] == 1
    assert dash["items"]["new_notices"][0]["id"] == n1["id"]
    assert dash["items"]["overdue_replies"][0]["id"] == n2["id"]
    assert dash["items"]["closed_matters"][0]["id"] == n3["id"]

    # Verify M5 comms reminder hook
    reminders = asyncio.run(
        N.get_upcoming_notice_reminders(db, str(ctx["org_id"]), within_days=7, as_of=today)
    )
    # Expect: n1 upcoming deadline, n1 upcoming hearing, n2 overdue reply (n3 excluded)
    assert len(reminders) == 3
    by_type = {r["reminder_type"]: r for r in reminders}
    assert set(by_type.keys()) == {"OVERDUE_REPLY", "UPCOMING_REPLY_DEADLINE", "UPCOMING_HEARING"}
    assert by_type["OVERDUE_REPLY"]["is_overdue"] is True
    assert by_type["OVERDUE_REPLY"]["days_remaining"] == -2
    assert by_type["OVERDUE_REPLY"]["client_name"] == "Apex Precision Pvt Ltd"
    assert by_type["OVERDUE_REPLY"]["client_email"] == "cfo@apexpres.in"
    assert by_type["UPCOMING_REPLY_DEADLINE"]["reference_number"] == "GST-NEW-UPCOMING"
    assert by_type["UPCOMING_HEARING"]["days_remaining"] == 6
