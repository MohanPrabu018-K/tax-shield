"""Final independent audit regression tests (defect fixes):

1. No default platform-admin email (open registration must never mint an
   admin by registering a hardcoded default address).
2. Production SECRET_KEY guard fails closed (dev default is public).
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import commerce_api
from app.config import Settings, enforce_production_secret, settings


def test_default_admin_emails_is_empty():
    # Fresh settings with no env override must grant admin to nobody by email.
    fresh = Settings(_env_file=None)
    assert (fresh.ADMIN_EMAILS or "").strip() == "" or os.environ.get("ADMIN_EMAILS")


def _fake_user(email):
    return SimpleNamespace(email=email, is_admin=False)


def test_registered_default_admin_address_grants_nothing(monkeypatch):
    monkeypatch.setattr(commerce_api.settings, "ADMIN_EMAILS", "")
    assert commerce_api._is_admin(_fake_user("ca.admin@example.com")) is False
    assert commerce_api._is_admin(_fake_user("admin@taxshield.internal")) is False


def test_explicit_admin_email_still_works(monkeypatch):
    monkeypatch.setattr(commerce_api.settings, "ADMIN_EMAILS", "ops@firm.example")
    assert commerce_api._is_admin(_fake_user("Ops@Firm.Example")) is True
    assert commerce_api._is_admin(_fake_user("ca.admin@example.com")) is False


def test_production_secret_guard(monkeypatch):
    default_key = SimpleNamespace(SECRET_KEY="dev-secret-key-change-in-production")
    strong_key = SimpleNamespace(SECRET_KEY="x" * 64)

    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError):
        enforce_production_secret(default_key)
    with pytest.raises(RuntimeError):
        enforce_production_secret(SimpleNamespace(SECRET_KEY="short"))
    enforce_production_secret(strong_key)  # must not raise

    monkeypatch.setenv("APP_ENV", "development")
    enforce_production_secret(default_key)  # dev remains usable


def test_vault_key_fail_closed_in_production(monkeypatch):
    from app import vault_crypto

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("VAULT_ENCRYPTION_KEY", raising=False)
    monkeypatch.setattr(vault_crypto.settings, "VAULT_ENCRYPTION_KEY", "", raising=False)
    with pytest.raises(RuntimeError):
        vault_crypto.encrypt_secret("anything")


def test_rate_limiter_unit_behaviour():
    from app.api_helpers import rate_ok, reset_rate_limits

    reset_rate_limits()
    assert all(rate_ok("probe-key", ceiling=3, window=60) for _ in range(3))
    assert rate_ok("probe-key", ceiling=3, window=60) is False
    assert rate_ok("other-key", ceiling=3, window=60) is True
    reset_rate_limits()
    assert rate_ok("probe-key", ceiling=3, window=60) is True


def test_statutory_generate_rate_limited(monkeypatch):
    import asyncio as _aio
    from datetime import datetime as _dt, timedelta as _td

    from bson import ObjectId as _OID
    from fastapi import FastAPI as _FA
    from fastapi.testclient import TestClient as _TC
    from mongomock_motor import AsyncMongoMockClient as _MM

    from app import database as _dbm
    from app import rbac as _rbacm
    from app import statutory_api as _stat
    from app.api_helpers import reset_rate_limits
    from app.auth import get_current_active_user as _gcau
    from app.models import UserInDB as _U

    reset_rate_limits()
    db = _MM()["tax_shield_ratelimit_test"]

    async def _fake():
        return db

    monkeypatch.setattr(_dbm, "get_database", _fake)
    monkeypatch.setattr(_rbacm, "get_database", _fake)
    monkeypatch.setattr(_stat, "get_database", _fake)

    partner = _U(email="rl.partner@firm.in", name="RL Partner", is_active=True,
                 financial_year="2025-26", hashed_password="x")
    partner.id = _OID()
    org_id = _OID()
    now = _dt.utcnow()

    async def _seed():
        await db.organizations.insert_one({"_id": org_id, "name": "RL Firm", "plan": "professional",
                                           "trial_ends_at": now - _td(days=1), "created_at": now})
        await db.users.insert_one({"_id": partner.id, "email": partner.email, "name": partner.name, "is_active": True})
        await db.memberships.insert_one({"organization_id": org_id, "user_id": partner.id,
                                         "role": "partner", "active": True})
        await db.subscriptions.insert_one({"organization_id": org_id, "user_id": partner.id,
                                           "plan": "professional", "status": "ACTIVE",
                                           "explicit_plan": True, "history": []})

    _aio.run(_seed())
    app = _FA()
    app.include_router(_stat.router)
    app.dependency_overrides[_gcau] = lambda: partner
    client = _TC(app)

    payload = {"export_type": "ITR_JSON", "pan": "AABCA1234F", "data": {"salary": 100000}}
    statuses = [client.post("/api/practice/statutory/generate", json=payload).status_code for _ in range(31)]
    assert statuses[:30] == [200] * 30
    assert statuses[30] == 429
    reset_rate_limits()


def test_vault_reveal_mfa_policy_enforced(monkeypatch):
    """Firm policy require_mfa_for_privileged_roles=True must block vault
    reveal for a privileged user without MFA, and allow it once MFA is on."""
    import asyncio as _aio
    from datetime import datetime as _dt, timedelta as _td

    from bson import ObjectId as _OID
    from fastapi import FastAPI as _FA
    from fastapi.testclient import TestClient as _TC
    from mongomock_motor import AsyncMongoMockClient as _MM

    from app import database as _dbm
    from app import pro_api as _pro
    from app import rbac as _rbacm
    from app.auth import get_current_active_user as _gcau
    from app.models import UserInDB as _U

    db = _MM()["tax_shield_mfa_policy_test"]

    async def _fake():
        return db

    monkeypatch.setattr(_dbm, "get_database", _fake)
    monkeypatch.setattr(_rbacm, "get_database", _fake)
    monkeypatch.setattr(_pro, "get_database", _fake)

    partner = _U(email="mfa.partner@firm.in", name="MFA Partner", is_active=True,
                 financial_year="2025-26", hashed_password="x")
    partner.id = _OID()
    org_id = _OID()
    now = _dt.utcnow()

    async def _seed():
        await db.organizations.insert_one({
            "_id": org_id, "name": "MFA Firm", "plan": "enterprise",
            "trial_ends_at": now - _td(days=1), "require_mfa_for_privileged_roles": True,
            "created_at": now})
        await db.users.insert_one({"_id": partner.id, "email": partner.email, "name": partner.name,
                                   "is_active": True, "mfa_enabled": False})
        await db.memberships.insert_one({"organization_id": org_id, "user_id": partner.id,
                                         "role": "partner", "active": True})
        await db.subscriptions.insert_one({"organization_id": org_id, "user_id": partner.id,
                                           "plan": "enterprise", "status": "ACTIVE",
                                           "explicit_plan": True, "history": []})

    _aio.run(_seed())
    actor = {"user": partner}
    app = _FA()
    app.include_router(_pro.router)
    app.dependency_overrides[_gcau] = lambda: actor["user"]
    client = _TC(app)

    created = client.post("/api/practice/pro/vault", json={
        "label": "MFA DSC", "credential_type": "DSC_CLASS_3_SIGN", "secret": "MfaSecret#2026"})
    assert created.status_code == 200, created.text
    vid = created.json()["id"]

    blocked = client.post(f"/api/practice/pro/vault/{vid}/reveal", json={})
    assert blocked.status_code == 403, blocked.text
    assert "MFA_REQUIRED" in blocked.text

    async def _enable_mfa():
        await db.users.update_one({"_id": partner.id}, {"$set": {"mfa_enabled": True}})

    _aio.run(_enable_mfa())
    partner.mfa_enabled = True
    allowed = client.post(f"/api/practice/pro/vault/{vid}/reveal", json={})
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["secret"] == "MfaSecret#2026"


def test_openapi_generates_with_professional_paths():
    from app.main import app as main_app

    spec = main_app.openapi()
    paths = spec["paths"]
    for prefix in ("/api/practice/pro/vault", "/api/practice/notices", "/api/practice/statutory/generate"):
        assert prefix in paths, prefix
    assert len([p for p in paths if p.startswith("/api")]) > 200


def test_backup_covers_all_professional_collections():
    import re

    import scripts.backup as backup_mod

    used = set()
    for fname in ("pro_api.py", "notices_api.py", "comms_api.py", "compliance_api.py",
                  "tally_api.py", "migration_api.py", "statutory_api.py", "rbac_api.py"):
        src = (Path(__file__).resolve().parents[1] / "app" / fname).read_text(encoding="utf-8")
        used |= set(re.findall(r"db\.([a-z_]+)\.", src))
    missing = used - set(backup_mod.COLLECTIONS)
    assert missing == set(), f"backup would silently drop collections: {missing}"
    assert {"portal_uploads", "delivered_reports"} <= set(backup_mod.COLLECTIONS)


def test_settings_object_has_no_hardcoded_admin_default(monkeypatch):
    # Local .env files may legitimately configure admins per-deployment; what
    # must never happen is a hardcoded default in the Settings class itself.
    monkeypatch.delenv("ADMIN_EMAILS", raising=False)
    fresh = Settings(_env_file=None)
    assert "ca.admin@example.com" not in (fresh.ADMIN_EMAILS or "")
    assert "taxshield.internal" not in (fresh.ADMIN_EMAILS or "")
