"""Phase 14 - 12 independent testing personas (synthetic, offline).

Persona -> canonical RBAC role mapping with permission invariants, plus
portal-isolation probes for the Business Client and Individual Taxpayer
personas (two distinct client-role users must never see each other's data).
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
from app import pro_api, rbac as rbac_mod
from app.auth import get_current_active_user
from app.models import UserInDB
from app.rbac import (
    ALL_PERMISSIONS,
    CANONICAL_ROLES,
    FIRM_WIDE_ROLES,
    VIEWER_READ_ONLY_PERMISSIONS,
    normalize_role,
    resolve_permissions,
)

# Phase 14 persona catalogue: (persona, canonical role)
PERSONAS = [
    ("Solo CA", "ca"),
    ("CA Firm Owner", "firm_owner"),
    ("Managing Partner", "managing_partner"),
    ("GST Specialist", "gst_specialist"),
    ("TDS Specialist", "tax_specialist"),
    ("Tax Consultant", "tax_specialist"),
    ("Audit Manager", "manager"),
    ("Senior Accountant", "accountant"),
    ("Junior Accountant", "accountant"),
    ("Practice Administrator", "practice_admin"),
    ("Business Client", "client"),
    ("Individual Taxpayer", "client"),
]


def test_twelve_personas_map_to_canonical_roles():
    assert len(PERSONAS) == 12
    for _persona, role in PERSONAS:
        assert role in CANONICAL_ROLES
        assert resolve_permissions(role), role  # every persona role resolves permissions


def test_persona_permission_invariants():
    owner = resolve_permissions("firm_owner")
    assert set(ALL_PERMISSIONS) <= owner
    assert set(ALL_PERMISSIONS) <= resolve_permissions("managing_partner")

    viewer = resolve_permissions("viewer")
    assert viewer == set(VIEWER_READ_ONLY_PERMISSIONS)
    for forbidden in ("clients:write", "vault:unlock", "statutory:export", "notices:approve", "docs:write"):
        assert forbidden not in viewer

    client = resolve_permissions("client")
    assert "portal:access" in client
    for forbidden in ("vault:unlock", "vault:read_masked", "statutory:export", "notices:approve", "mca:manage", "tax:desk"):
        assert forbidden not in client

    # Firm-wide leadership vs assigned-client staff
    assert {"firm_owner", "managing_partner", "partner", "practice_admin"} <= FIRM_WIDE_ROLES
    assert "accountant" not in FIRM_WIDE_ROLES and "gst_specialist" not in FIRM_WIDE_ROLES

    # Legacy aliases used by older accounts
    assert normalize_role("owner") == "firm_owner"
    assert normalize_role("admin") == "practice_admin"
    assert normalize_role("ca_partner") == "firm_owner"
    assert normalize_role("garbage-role") == "viewer"


def _make_user(email, name):
    u = UserInDB(email=email, name=name, is_active=True, financial_year="2025-26", hashed_password="x")
    u.id = ObjectId()
    return u


@pytest.fixture()
def env(monkeypatch):
    db = AsyncMongoMockClient()["tax_shield_personas_test"]

    async def _fake():
        return db

    monkeypatch.setattr(db_mod, "get_database", _fake)
    monkeypatch.setattr(rbac_mod, "get_database", _fake)
    monkeypatch.setattr(pro_api, "get_database", _fake)

    actor = {"user": None}
    app = FastAPI()
    app.include_router(pro_api.router)
    app.dependency_overrides[get_current_active_user] = lambda: actor["user"]
    client = TestClient(app)

    org_id = ObjectId()
    now = datetime.utcnow()
    biz = _make_user("biz@apex.in", "Business Client CFO")
    indiv = _make_user("person@home.in", "Individual Taxpayer")
    partner = _make_user("partner@firm.in", "Partner")

    async def _seed():
        await db.organizations.insert_one({"_id": org_id, "name": "Persona Firm", "plan": "enterprise",
                                           "trial_ends_at": now - timedelta(days=1), "created_at": now})
        await db.users.insert_many([
            {"_id": biz.id, "email": biz.email, "name": biz.name, "is_active": True},
            {"_id": indiv.id, "email": indiv.email, "name": indiv.name, "is_active": True},
            {"_id": partner.id, "email": partner.email, "name": partner.name, "is_active": True},
        ])
        await db.memberships.insert_many([
            {"organization_id": org_id, "user_id": biz.id, "role": "client", "active": True},
            {"organization_id": org_id, "user_id": indiv.id, "role": "client", "active": True},
            {"organization_id": org_id, "user_id": partner.id, "role": "partner", "active": True},
        ])
        for u in (biz, indiv, partner):
            await db.subscriptions.insert_one({"organization_id": org_id, "user_id": u.id, "plan": "professional",
                                               "status": "ACTIVE", "explicit_plan": True, "history": []})
        await db.clients.insert_many([
            {"_id": ObjectId(), "organization_id": org_id, "user_id": partner.id, "name": "Apex Biz Pvt Ltd",
             "email": "biz@apex.in", "client_user_id": biz.id},
            {"_id": ObjectId(), "organization_id": org_id, "user_id": partner.id, "name": "Ramesh Individual",
             "email": "person@home.in", "client_user_id": indiv.id},
        ])

    asyncio.run(_seed())
    return db, client, actor, {"biz": biz, "indiv": indiv, "partner": partner}


def test_business_client_and_individual_taxpayer_isolation(env):
    _, client, actor, users = env

    actor["user"] = users["biz"]
    dash_biz = client.get("/api/practice/pro/portal/dashboard")
    assert dash_biz.status_code == 200, dash_biz.text
    assert "Apex Biz" in dash_biz.text and "Ramesh Individual" not in dash_biz.text

    actor["user"] = users["indiv"]
    dash_ind = client.get("/api/practice/pro/portal/dashboard")
    assert dash_ind.status_code == 200, dash_ind.text
    assert "Ramesh Individual" in dash_ind.text and "Apex Biz" not in dash_ind.text

    # Neither portal persona can reach firm-internal capabilities
    for label, user in (("biz", users["biz"]), ("indiv", users["indiv"])):
        actor["user"] = user
        assert client.get("/api/practice/pro/vault").status_code == 403, label
        assert client.get("/api/practice/pro/doc-intel").status_code == 403, label
        assert client.get("/api/practice/pro/advance-tax/schedules").status_code == 403, label
        assert client.get("/api/practice/pro/mca/entities").status_code == 403, label
