"""Phase 8 statutory preparation exports: schema validation, history, gating.

Synthetic fixtures only. Files are labelled VALIDATED_DRAFT_ONLY by the
engine - never portal-ready, never auto-filed.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import sys

from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import database as db_mod
from app import rbac as rbac_mod
from app import statutory_api
from app.auth import get_current_active_user
from app.models import UserInDB


def _user(email, name):
    u = UserInDB(email=email, name=name, is_active=True, financial_year="2025-26", hashed_password="x")
    u.id = ObjectId()
    return u


@pytest.fixture()
def env(monkeypatch):
    db = AsyncMongoMockClient()["tax_shield_statutory_test"]

    async def _fake():
        return db

    monkeypatch.setattr(db_mod, "get_database", _fake)
    monkeypatch.setattr(rbac_mod, "get_database", _fake)
    monkeypatch.setattr(statutory_api, "get_database", _fake)

    actor = {"user": None}
    app = FastAPI()
    app.include_router(statutory_api.router)
    app.dependency_overrides[get_current_active_user] = lambda: actor["user"]
    client = TestClient(app)

    org_id = ObjectId()
    now = datetime.utcnow()
    partner = _user("partner@statfirm.in", "Partner")
    gst = _user("gst@statfirm.in", "GST Spec")
    client_doc_id = ObjectId()

    async def _seed():
        await db.organizations.insert_one({"_id": org_id, "name": "Stat Firm", "plan": "professional",
                                           "trial_ends_at": now - timedelta(days=2), "created_at": now})
        await db.users.insert_many([
            {"_id": partner.id, "email": partner.email, "name": partner.name, "is_active": True},
            {"_id": gst.id, "email": gst.email, "name": gst.name, "is_active": True},
        ])
        await db.memberships.insert_many([
            {"organization_id": org_id, "user_id": partner.id, "role": "partner", "active": True},
            {"organization_id": org_id, "user_id": gst.id, "role": "gst_specialist", "active": True},
        ])
        await db.subscriptions.insert_many([
            {"organization_id": org_id, "user_id": partner.id, "plan": "professional",
             "status": "ACTIVE", "explicit_plan": True, "history": []},
            {"organization_id": org_id, "user_id": gst.id, "plan": "professional",
             "status": "ACTIVE", "explicit_plan": True, "history": []},
        ])
        await db.clients.insert_one({
            "_id": client_doc_id, "organization_id": org_id, "user_id": partner.id,
            "name": "Apex Precision Pvt Ltd", "pan": "AABCA1234F",
            "gstin": "27AABCA1234F1Z5", "email": "cfo@apex.in",
        })
        await db.client_assignments.insert_one(
            {"organization_id": org_id, "client_id": str(client_doc_id), "user_id": gst.id})

    asyncio.run(_seed())

    def as_user(u):
        actor["user"] = u

    return db, client, as_user, partner, gst, client_doc_id


def test_itr_json_validates_against_fixture(env):
    _, client, as_user, partner, _, client_doc_id = env
    as_user(partner)
    r = client.post("/api/practice/statutory/generate", json={
        "export_type": "ITR_JSON", "client_id": str(client_doc_id),
        "financial_year": "2025-26", "assessment_year": "2026-27", "pan": "AABCA1234F",
        "data": {"salary": 1200000, "other_sources": 50000, "deductions": 150000,
                 "tds_paid": 80000, "regime": "new", "itr_form": "ITR-1"},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["export_type"] == "ITR_JSON"
    assert body["validation_status"] == "VALIDATED_DRAFT_ONLY"
    assert body["validation_passed"] is True
    assert body["payload"]["IncomeDeductions"]["GrossTotalIncome"] == 1250000


def test_itr_invalid_pan_reports_validation_errors_not_portal_ready(env):
    _, client, as_user, partner, _, _ = env
    as_user(partner)
    r = client.post("/api/practice/statutory/generate", json={
        "export_type": "ITR_JSON", "pan": "BAD",
        "data": {"salary": 100000},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["validation_passed"] is False
    assert body["validation_status"] == "VALIDATION_FAILED"
    assert any(e["code"] == "INVALID_PAN" for e in body["validation_errors"])


def test_gstr1_requires_gst_permission_and_history_records(env):
    _, client, as_user, partner, gst, client_doc_id = env
    as_user(gst)
    r = client.post("/api/practice/statutory/generate", json={
        "export_type": "GSTR1_JSON", "client_id": str(client_doc_id),
        "gstin": "27AABCA1234F1Z5", "fp": "092025",
        "data": {"b2b": [], "b2cl": [], "b2cs": []},
    })
    assert r.status_code == 200, r.text
    assert r.json()["export_type"] == "GSTR1_JSON"

    hist = client.get("/api/practice/statutory/history", params={"client_id": str(client_doc_id)})
    assert hist.status_code == 200, hist.text
    assert hist.json()["count"] >= 1

    # GST specialist lacks tax desk -> ITR generation forbidden at domain gate
    denied = client.post("/api/practice/statutory/generate", json={
        "export_type": "ITR_JSON", "client_id": str(client_doc_id),
        "pan": "AABCA1234F", "data": {"salary": 1},
    })
    assert denied.status_code == 403


def test_unsupported_export_type_rejected(env):
    _, client, as_user, partner, _, _ = env
    as_user(partner)
    r = client.post("/api/practice/statutory/generate", json={"export_type": "NOPE"})
    assert r.status_code == 422
