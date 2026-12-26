"""Milestone M2 tests — Granular RBAC (12 roles), Multi-Tenancy, Client/Engagement ACLs,
Restricted Documents, Practice Finance Access, SQC-1 Maker-Checker, Session Revocation,
Access Logs, Audit Events, Vault Crypto, and Backup/Restore Round-Trip.

Runs 100% offline using FastAPI TestClient + mongomock / mongomock_motor.
"""
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import mongomock
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
import jwt
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import auth as auth_mod
from app import database as db_mod
from app import rbac as rbac_mod
from app import vault_crypto
from app.config import settings
from app.main import app


def _make_mock_db(name: str = "tax_shield_rbac_test"):
    client = AsyncMongoMockClient()
    return client[name]


@pytest.fixture()
def offline_env(monkeypatch, tmp_path):
    """Wire the full FastAPI `app` against an isolated in-memory AsyncMongoMockClient."""
    db = _make_mock_db()

    async def _fake_get_db():
        return db

    monkeypatch.setattr(db_mod, "get_database", _fake_get_db)
    for mod_name, mod in list(sys.modules.items()):
        if mod_name.startswith("app.") and mod is not None and hasattr(mod, "get_database"):
            monkeypatch.setattr(mod, "get_database", _fake_get_db)

    # Isolate uploads directory and relax rate limiters for offline suite
    from app import api as api_mod
    from app import commerce_api as comm_mod

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(api_mod, "_UPLOAD_DIR", upload_dir)
    api_mod._auth_hits.clear()
    comm_mod._rate.clear()

    return db, TestClient(app)


def _register_and_headers(client: TestClient, email: str, name: str, password: str = "SecurePass123!"):
    r = client.post("/api/register", json={"email": email, "name": name, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


def _login_headers(client: TestClient, email: str, password: str = "SecurePass123!"):
    r = client.post("/api/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. All 12 Canonical Roles & Legacy Aliases
# ---------------------------------------------------------------------------

def test_all_12_roles_and_legacy_aliases(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "owner@firmA.in", "Firm Owner")

    # Ensure organization exists via /api/rbac/me
    me = client.get("/api/rbac/me", headers=owner_hdr)
    assert me.status_code == 200, me.text
    assert me.json()["role"] == "firm_owner"
    assert me.json()["is_firm_wide"] is True
    org_id = me.json()["organization_id"]

    # Upgrade org plan to enterprise so seat cap (100) allows adding all 11 other roles
    asyncio.run(
        db.organizations.update_one(
            {"_id": ObjectId(org_id)},
            {"$set": {"plan": "enterprise"}},
        )
    )

    roles_catalog = client.get("/api/rbac/roles", headers=owner_hdr).json()
    assert len(roles_catalog["roles"]) == 12
    assert {r["role"] for r in roles_catalog["roles"]} == set(rbac_mod.CANONICAL_ROLES)

    # Verify legacy aliases normalize cleanly
    assert rbac_mod.normalize_role("owner") == "firm_owner"
    assert rbac_mod.normalize_role("admin") == "practice_admin"
    assert rbac_mod.normalize_role("employee") == "accountant"

    # Provision one member for every remaining canonical role and verify /api/rbac/me
    for role in rbac_mod.CANONICAL_ROLES:
        if role == "firm_owner":
            continue
        email = f"{role}@firmA.in"
        add_r = client.post(
            "/api/rbac/members",
            json={
                "email": email,
                "name": f"User {role}",
                "role": role,
                "password": "MemberPass123!",
            },
            headers=owner_hdr,
        )
        assert add_r.status_code == 200, f"failed adding {role}: {add_r.text}"
        _, m_hdr = _login_headers(client, email, "MemberPass123!")
        m_me = client.get("/api/rbac/me", headers=m_hdr)
        assert m_me.status_code == 200
        assert m_me.json()["role"] == role
        assert m_me.json()["organization_id"] == org_id
        if role in rbac_mod.FIRM_WIDE_ROLES:
            assert m_me.json()["is_firm_wide"] is True
        else:
            assert m_me.json()["is_firm_wide"] is False


# ---------------------------------------------------------------------------
# 2. Cross-Tenant Isolation (Firm A vs Firm B)
# ---------------------------------------------------------------------------

def test_cross_tenant_isolation(offline_env):
    db, client = offline_env
    _, hdr_a = _register_and_headers(client, "ownerA@firmA.in", "Owner A")
    _, hdr_b = _register_and_headers(client, "ownerB@firmB.in", "Owner B")

    # Firm A creates client, task, workpaper, invoice, and document
    c_a = client.post(
        "/api/practice/clients",
        json={"name": "Firm A Client", "pan": "ABCDE1234F", "entity_type": "pvt_ltd"},
        headers=hdr_a,
    )
    assert c_a.status_code == 200, c_a.text
    cid_a = c_a.json()["id"]

    t_a = client.post(
        "/api/practice/tasks",
        json={"title": "Firm A ITR", "client_id": cid_a, "client_name": "Firm A Client"},
        headers=hdr_a,
    )
    assert t_a.status_code == 200
    tid_a = t_a.json()["id"]

    inv_a = client.post(
        "/api/practice/finance/invoices",
        json={"client_id": cid_a, "client_name": "Firm A Client", "amount": 10000},
        headers=hdr_a,
    )
    assert inv_a.status_code == 200
    inv_id_a = inv_a.json()["id"]

    doc_a = client.post(
        "/api/documents",
        data={"document_type": "invoice", "financial_year": "2024-25", "client_id": cid_a},
        files={"file": ("a_secret.pdf", b"%PDF-1.4 firm-a", "application/pdf")},
        headers=hdr_a,
    )
    assert doc_a.status_code == 200
    did_a = doc_a.json()["_id"]

    # Firm B cannot view or mutate any Firm A resource
    assert client.get(f"/api/practice/clients/{cid_a}/360", headers=hdr_b).status_code in (403, 404)
    assert client.patch(
        f"/api/practice/tasks/{tid_a}/transition",
        json={"target_status": "IN_PROGRESS"},
        headers=hdr_b,
    ).status_code in (403, 404)
    assert client.post(
        "/api/practice/finance/receipts",
        json={"invoice_id": inv_id_a, "amount": 5000},
        headers=hdr_b,
    ).status_code in (403, 404)
    assert client.get(f"/api/documents/{did_a}/download", headers=hdr_b).status_code in (403, 404)
    assert client.get("/api/practice/clients", headers=hdr_b).json() == []
    assert client.get("/api/practice/finance/invoices", headers=hdr_b).json() == []


def test_gst_source_import_reconciliation_history_and_tenant_isolation(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "gst-owner@firm.in", "GST Owner")
    _, other_hdr = _register_and_headers(client, "gst-other@firm.in", "Other Firm")
    firm_client = client.post(
        "/api/practice/clients",
        json={"name": "GST Client", "pan": "AAACG1234F", "gstin": "27AAPFU0939F1ZV"},
        headers=owner_hdr,
    )
    assert firm_client.status_code == 200, firm_client.text
    client_id = firm_client.json()["id"]

    invalid = client.post(
        "/api/practice/gst/sources/import",
        data={"client_id": client_id, "source_type": "books"},
        files={"file": ("books.json", b'[{"invoice_number":"INV-1","vendor_gstin":"invalid","total_tax":10}]', "application/json")},
        headers=owner_hdr,
    )
    assert invalid.status_code == 422
    assert asyncio.run(db.gst_source_records.count_documents({})) == 0

    books_records = [
        {"invoice_number": "INV-1", "vendor_gstin": "27AAPFU0939F1ZV", "total_tax": 118},
    ]
    portal_records = [
        {"invoice_number": "INV-1", "vendor_gstin": "29AADCB2230M1ZP", "total_tax": 118},
        {"invoice_number": "INV-2", "vendor_gstin": "29AADCB2230M1ZP", "total_tax": 59},
    ]
    books = client.post(
        "/api/practice/gst/sources/import",
        data={"client_id": client_id, "source_type": "books"},
        files={"file": ("purchase.json", json.dumps(books_records), "application/json")},
        headers=owner_hdr,
    )
    portal = client.post(
        "/api/practice/gst/sources/import",
        data={"client_id": client_id, "source_type": "portal_2b"},
        files={"file": ("gstr2b.json", json.dumps(portal_records), "application/json")},
        headers=owner_hdr,
    )
    assert books.status_code == 200, books.text
    assert portal.status_code == 200, portal.text
    assert books.json()["source_origin"] == "user_import"
    assert books.json()["government_data"] is False
    assert books.json()["record_count"] == 1

    run = client.post(
        "/api/practice/gst/reconcile-8way",
        json={
            "client_id": client_id,
            "books_source_id": books.json()["id"],
            "portal_source_id": portal.json()["id"],
            "tolerance": 1,
        },
        headers=owner_hdr,
    )
    assert run.status_code == 200, run.text
    result = run.json()["results"]
    assert result["matched_count"] == 0
    assert len(result["gstin_mismatches"]) == 1
    assert len(result["missing_in_books"]) == 1
    assert asyncio.run(db.gst_reconciliation_runs.count_documents({"client_id": client_id})) == 1

    history = client.get("/api/practice/gst/reconciliation-runs", params={"client_id": client_id}, headers=owner_hdr)
    assert history.status_code == 200
    assert history.json()[0]["id"] == run.json()["id"]
    assert client.get("/api/practice/gst/sources", params={"client_id": client_id}, headers=other_hdr).status_code in (403, 404)


def test_workpaper_evidence_and_maker_checker_review(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "audit-owner@firm.in", "Audit Owner")
    _, other_hdr = _register_and_headers(client, "audit-other@firm.in", "Other Firm")
    firm_client = client.post(
        "/api/practice/clients",
        json={"name": "Audit Client", "pan": "AAACA1234F"},
        headers=owner_hdr,
    ).json()
    unassigned_client = client.post(
        "/api/practice/clients",
        json={"name": "Different Audit Client", "pan": "AAACB1234F"},
        headers=owner_hdr,
    ).json()
    client_id = firm_client["id"]
    partner = client.post(
        "/api/rbac/members",
        json={
            "email": "reviewer@audit-firm.in",
            "name": "Independent Reviewer",
            "role": "partner",
            "password": "MemberPass123!",
            "client_ids": [client_id],
        },
        headers=owner_hdr,
    )
    assert partner.status_code == 200, partner.text
    _, partner_hdr = _login_headers(client, "reviewer@audit-firm.in", "MemberPass123!")
    accountant = client.post(
        "/api/rbac/members",
        json={
            "email": "assigned-accountant@audit-firm.in",
            "name": "Assigned Accountant",
            "role": "accountant",
            "password": "MemberPass123!",
            "client_ids": [unassigned_client["id"]],
        },
        headers=owner_hdr,
    )
    assert accountant.status_code == 200, accountant.text
    _, accountant_hdr = _login_headers(client, "assigned-accountant@audit-firm.in", "MemberPass123!")
    workpaper = client.post(
        "/api/practice/workpapers",
        json={"title": "Bank confirmation", "client_id": client_id},
        headers=owner_hdr,
    ).json()

    upload = client.post(
        f"/api/practice/workpapers/{workpaper['id']}/evidence",
        files={"file": ("confirmation.pdf", b"%PDF-1.4 evidence", "application/pdf")},
        headers=owner_hdr,
    )
    assert upload.status_code == 200, upload.text
    evidence = upload.json()
    assert evidence["file_size"] > 0
    assert "file_path" not in evidence
    invalid_upload = client.post(
        f"/api/practice/workpapers/{workpaper['id']}/evidence",
        files={"file": ("malware.exe", b"not a pdf", "application/octet-stream")},
        headers=owner_hdr,
    )
    assert invalid_upload.status_code in (413, 422)

    downloaded = client.get(
        f"/api/practice/workpapers/{workpaper['id']}/evidence/{evidence['id']}",
        headers=owner_hdr,
    )
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"%PDF-")
    assert client.get(
        f"/api/practice/workpapers/{workpaper['id']}/evidence/{evidence['id']}",
        headers=other_hdr,
    ).status_code in (403, 404)
    assert client.get(
        f"/api/practice/workpapers/{workpaper['id']}/evidence/{evidence['id']}",
        headers=accountant_hdr,
    ).status_code == 403
    assert client.patch(f"/api/practice/workpapers/{workpaper['id']}/submit", headers=owner_hdr).status_code == 200
    assert client.patch(
        f"/api/practice/workpapers/{workpaper['id']}/review",
        json={"decision": "APPROVED"},
        headers=owner_hdr,
    ).status_code == 403
    revision = client.patch(
        f"/api/practice/workpapers/{workpaper['id']}/review",
        json={"decision": "REVISION_REQUESTED", "notes": "Attach bank statement page"},
        headers=partner_hdr,
    )
    assert revision.status_code == 200, revision.text
    assert revision.json()["sign_off_status"] == "REVISION_REQUESTED"
    assert client.patch(f"/api/practice/workpapers/{workpaper['id']}/submit", headers=owner_hdr).status_code == 200
    approval = client.patch(
        f"/api/practice/workpapers/{workpaper['id']}/review",
        json={"decision": "APPROVED", "notes": "Evidence reviewed"},
        headers=partner_hdr,
    )
    assert approval.status_code == 200, approval.text
    saved = client.get("/api/practice/workpapers", params={"client_id": client_id}, headers=owner_hdr).json()[0]
    assert "file_path" not in saved["evidence"][0]
    assert saved["sign_off_status"] == "APPROVED"
    assert [entry["action"] for entry in saved["review_history"]] == [
        "SUBMITTED", "REVISION_REQUESTED", "SUBMITTED", "APPROVED",
    ]
    actions = {event["action"] for event in asyncio.run(db.audit_events.find({}).to_list(None))}
    assert {"WORKPAPER_EVIDENCE_ATTACHED", "WORKPAPER_SUBMITTED", "REVIEW_REVISION_REQUESTED", "REVIEW_APPROVED"} <= actions


def test_scenario_update_delete_are_owner_and_tenant_scoped(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "scenario-owner@firm.in", "Scenario Owner")
    _, other_hdr = _register_and_headers(client, "scenario-other@firm.in", "Other Owner")
    created = client.post(
        "/api/scenarios",
        json={"name": "Old regime", "estimated_income": 100000, "is_current": True},
        headers=owner_hdr,
    )
    assert created.status_code == 200, created.text
    scenario_id = created.json().get("id") or created.json()["_id"]

    updated = client.patch(
        f"/api/scenarios/{scenario_id}",
        json={"name": "Updated regime", "estimated_deductions": 15000},
        headers=owner_hdr,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Updated regime"
    assert updated.json()["estimated_deductions"] == 15000
    assert client.patch(f"/api/scenarios/{scenario_id}", json={"name": "   "}, headers=owner_hdr).status_code == 422
    assert client.patch(f"/api/scenarios/{scenario_id}", json={"name": "Stolen"}, headers=other_hdr).status_code == 404
    assert client.delete(f"/api/scenarios/{scenario_id}", headers=other_hdr).status_code == 404
    assert client.delete(f"/api/scenarios/{scenario_id}", headers=owner_hdr).status_code == 200
    assert client.get("/api/scenarios", headers=owner_hdr).json() == []


def test_gst_reconcile_inline_contract_backward_compatible(offline_env):
    """Pre-source-import callers post inline records; that contract must keep
    working (validated, unpersisted) alongside the persisted-source flow."""
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "gst-inline@firm.in", "GST Inline Owner")
    run = client.post(
        "/api/practice/gst/reconcile-8way",
        json={
            "books_records": [{"invoice_number": "INV-1", "vendor_gstin": "27AAPFU0939F1ZV", "total_tax": 118}],
            "portal_2b_records": [{"invoice_number": "INV-1", "vendor_gstin": "27AAPFU0939F1ZV", "total_tax": 118}],
        },
        headers=owner_hdr,
    )
    assert run.status_code == 200, run.text
    assert run.json()["matched_count"] == 1
    # Inline mode persists nothing.
    assert asyncio.run(db.gst_reconciliation_runs.count_documents({})) == 0
    # Invalid inline rows are rejected with the same validation as imports.
    bad = client.post(
        "/api/practice/gst/reconcile-8way",
        json={"books_records": [{"invoice_number": "INV-1", "vendor_gstin": "junk", "total_tax": 1}],
              "portal_2b_records": []},
        headers=owner_hdr,
    )
    assert bad.status_code == 422


def test_workpaper_evidence_download_contained_to_upload_store(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "wp-contain@firm.in", "WP Contain Owner")
    firm_client = client.post(
        "/api/practice/clients",
        json={"name": "Contain Client", "pan": "AAACG1234F"},
        headers=owner_hdr,
    ).json()
    wp = client.post(
        "/api/practice/workpapers",
        json={"title": "Containment check", "client_id": firm_client["id"]},
        headers=owner_hdr,
    ).json()
    upload = client.post(
        f"/api/practice/workpapers/{wp['id']}/evidence",
        files={"file": ("evidence.pdf", b"%PDF-1.4 ok", "application/pdf")},
        headers=owner_hdr,
    )
    assert upload.status_code == 200, upload.text
    evidence_id = upload.json()["id"]

    # Tamper: point the stored path outside the uploads store.
    from bson import ObjectId as _OID

    asyncio.run(db.workpapers.update_one(
        {"_id": _OID(wp["id"])},
        {"$set": {"evidence.0.file_path": str(Path(__file__).resolve())}},
    ))
    leaked = client.get(
        f"/api/practice/workpapers/{wp['id']}/evidence/{evidence_id}",
        headers=owner_hdr,
    )
    assert leaked.status_code == 404
    assert b"test_rbac_security" not in leaked.content


# ---------------------------------------------------------------------------
# 3. Cross-Client Isolation & Engagement ACLs
# ---------------------------------------------------------------------------

def test_cross_client_isolation_and_access_logs(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "owner@firmC.in", "Owner C")

    c_x = client.post(
        "/api/practice/clients",
        json={"name": "Client X", "pan": "AAACX1111A"},
        headers=owner_hdr,
    ).json()
    c_y = client.post(
        "/api/practice/clients",
        json={"name": "Client Y", "pan": "AAACY2222B"},
        headers=owner_hdr,
    ).json()
    cid_x, cid_y = c_x["id"], c_y["id"]

    # Create tasks & workpapers for both clients
    t_x = client.post(
        "/api/practice/tasks",
        json={"title": "Task X", "client_id": cid_x, "client_name": "Client X"},
        headers=owner_hdr,
    ).json()
    t_y = client.post(
        "/api/practice/tasks",
        json={"title": "Task Y", "client_id": cid_y, "client_name": "Client Y"},
        headers=owner_hdr,
    ).json()

    # Add an accountant assigned ONLY to Client X
    m_res = client.post(
        "/api/rbac/members",
        json={
            "email": "acc@firmC.in",
            "name": "Staff Accountant",
            "role": "accountant",
            "password": "MemberPass123!",
            "client_ids": [cid_x],
        },
        headers=owner_hdr,
    )
    assert m_res.status_code == 200, m_res.text

    _, acc_hdr = _login_headers(client, "acc@firmC.in", "MemberPass123!")

    # Allowed on Client X
    assert client.get(f"/api/practice/clients/{cid_x}/360", headers=acc_hdr).status_code == 200
    listed_clients = client.get("/api/practice/clients", headers=acc_hdr).json()
    assert [c["id"] for c in listed_clients] == [cid_x]
    listed_tasks = client.get("/api/practice/tasks", headers=acc_hdr).json()
    assert [t["id"] for t in listed_tasks] == [t_x["id"]]

    # Denied (403) on unassigned Client Y
    assert client.get(f"/api/practice/clients/{cid_y}/360", headers=acc_hdr).status_code == 403
    assert client.get("/api/practice/tasks", params={"client_id": cid_y}, headers=acc_hdr).status_code == 403
    assert client.patch(
        f"/api/practice/tasks/{t_y['id']}/transition",
        json={"target_status": "IN_PROGRESS"},
        headers=acc_hdr,
    ).status_code == 403
    assert client.post(
        "/api/practice/workpapers",
        json={"title": "Unauthorized WP", "client_id": cid_y},
        headers=acc_hdr,
    ).status_code == 403

    # Verify ACCESS_DENIED logged in access_logs
    logs = client.get("/api/rbac/access-logs", params={"event": "ACCESS_DENIED"}, headers=owner_hdr).json()["logs"]
    assert any(l.get("meta", {}).get("client_id") == cid_y for l in logs)


# ---------------------------------------------------------------------------
# 4. Restricted Documents & Practice Finance Access Control
# ---------------------------------------------------------------------------

def test_restricted_documents_and_practice_finance_permissions(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "owner@firmD.in", "Owner D")
    org_id = client.get("/api/rbac/me", headers=owner_hdr).json()["organization_id"]
    asyncio.run(db.organizations.update_one({"_id": ObjectId(org_id)}, {"$set": {"plan": "enterprise"}}))

    c_x = client.post(
        "/api/practice/clients",
        json={"name": "Restricted Client", "pan": "AAACR3333C"},
        headers=owner_hdr,
    ).json()
    cid_x = c_x["id"]

    # Owner uploads one normal document and one restricted document for Client X
    doc_normal = client.post(
        "/api/documents",
        data={"document_type": "invoice", "financial_year": "2024-25", "client_id": cid_x, "restricted": "false"},
        files={"file": ("normal.pdf", b"%PDF-1.4 normal", "application/pdf")},
        headers=owner_hdr,
    ).json()
    doc_restricted = client.post(
        "/api/documents",
        data={"document_type": "other", "financial_year": "2024-25", "client_id": cid_x, "restricted": "true"},
        files={"file": ("partner_memo.pdf", b"%PDF-1.4 top-secret", "application/pdf")},
        headers=owner_hdr,
    ).json()

    # Provision roles assigned to Client X
    for role in ("accountant", "audit_staff", "gst_specialist", "tax_specialist", "manager", "client", "viewer"):
        r = client.post(
            "/api/rbac/members",
            json={
                "email": f"{role}@firmD.in",
                "name": f"Role {role}",
                "role": role,
                "password": "MemberPass123!",
                "client_ids": [cid_x],
            },
            headers=owner_hdr,
        )
        assert r.status_code == 200, r.text

    # Accountant lacks docs:restricted_read -> sees normal doc, 403 on restricted download
    _, acc_hdr = _login_headers(client, "accountant@firmD.in", "MemberPass123!")
    acc_docs = client.get("/api/documents", headers=acc_hdr).json()
    assert [d["_id"] for d in acc_docs] == [doc_normal["_id"]]
    assert client.get(f"/api/documents/{doc_normal['_id']}/download", headers=acc_hdr).status_code == 200
    assert client.get(f"/api/documents/{doc_restricted['_id']}/download", headers=acc_hdr).status_code == 403

    # Client & Viewer also blocked from restricted document
    for rname in ("client", "viewer"):
        _, hdr = _login_headers(client, f"{rname}@firmD.in", "MemberPass123!")
        assert client.get(f"/api/documents/{doc_restricted['_id']}/download", headers=hdr).status_code == 403

    # Audit staff HAS docs:restricted_read -> can download restricted audit memo
    _, aud_hdr = _login_headers(client, "audit_staff@firmD.in", "MemberPass123!")
    assert client.get(f"/api/documents/{doc_restricted['_id']}/download", headers=aud_hdr).status_code == 200

    # Practice Finance: blocked (403) for accountant, audit_staff, gst_specialist, tax_specialist, client, viewer
    for rname in ("accountant", "audit_staff", "gst_specialist", "tax_specialist", "client", "viewer"):
        _, hdr = _login_headers(client, f"{rname}@firmD.in", "MemberPass123!")
        assert client.get("/api/practice/finance/invoices", headers=hdr).status_code == 403
        assert client.get("/api/practice/finance/ageing", headers=hdr).status_code == 403
        assert client.post(
            "/api/practice/finance/invoices",
            json={"client_id": cid_x, "client_name": "Restricted Client", "amount": 5000},
            headers=hdr,
        ).status_code == 403

    # Manager has read-only practice_finance:read (GET 200, POST 403)
    _, mgr_hdr = _login_headers(client, "manager@firmD.in", "MemberPass123!")
    assert client.get("/api/practice/finance/invoices", headers=mgr_hdr).status_code == 200
    assert client.post(
        "/api/practice/finance/invoices",
        json={"client_id": cid_x, "client_name": "Restricted Client", "amount": 5000},
        headers=mgr_hdr,
    ).status_code == 403


# ---------------------------------------------------------------------------
# 5. Viewer Read-Only & Privilege Escalation Prevention
# ---------------------------------------------------------------------------

def test_viewer_readonly_and_privilege_escalation_blocked(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "owner@firmE.in", "Owner E")

    c = client.post(
        "/api/practice/clients",
        json={"name": "Esc Client", "pan": "AAACE4444D"},
        headers=owner_hdr,
    ).json()

    acc_mem = client.post(
        "/api/rbac/members",
        json={
            "email": "acc@firmE.in",
            "name": "Acc E",
            "role": "accountant",
            "password": "MemberPass123!",
            "client_ids": [c["id"]],
        },
        headers=owner_hdr,
    ).json()
    client.post(
        "/api/rbac/members",
        json={
            "email": "viewer@firmE.in",
            "name": "Viewer E",
            "role": "viewer",
            "password": "MemberPass123!",
            "client_ids": [c["id"]],
        },
        headers=owner_hdr,
    )

    _, viewer_hdr = _login_headers(client, "viewer@firmE.in", "MemberPass123!")
    _, acc_hdr = _login_headers(client, "acc@firmE.in", "MemberPass123!")

    # Viewer blocked on all mutations across api.py, saas_api.py, practice_api.py, rbac_api.py
    assert client.post(
        "/api/transactions",
        json={"date": "2024-06-01", "description": "Salary", "amount": 1000, "transaction_type": "income", "category": "salary"},
        headers=viewer_hdr,
    ).status_code == 403
    assert client.post("/api/clients", json={"name": "X"}, headers=viewer_hdr).status_code == 403
    assert client.post("/api/practice/clients", json={"name": "X"}, headers=viewer_hdr).status_code == 403
    assert client.post("/api/practice/tasks", json={"title": "T", "client_id": c["id"]}, headers=viewer_hdr).status_code == 403
    assert client.post(
        "/api/documents",
        data={"document_type": "invoice", "financial_year": "2024-25"},
        files={"file": ("v.pdf", b"%PDF-1.4 v", "application/pdf")},
        headers=viewer_hdr,
    ).status_code == 403

    # Privilege escalation blocked: accountant & viewer cannot add/promote members or alter policy
    for hdr in (acc_hdr, viewer_hdr):
        assert client.patch(
            f"/api/rbac/members/{acc_mem['id']}",
            json={"role": "firm_owner"},
            headers=hdr,
        ).status_code == 403
        assert client.post(
            "/api/rbac/members",
            json={"email": "rogue@firmE.in", "role": "firm_owner"},
            headers=hdr,
        ).status_code == 403
        assert client.put(
            "/api/rbac/policy",
            json={"require_mfa_for_privileged_roles": False},
            headers=hdr,
        ).status_code == 403

    # Owner cannot demote the last active firm_owner
    members = client.get("/api/rbac/members", headers=owner_hdr).json()["members"]
    owner_mem = next(m for m in members if m["role"] == "firm_owner")
    assert client.patch(
        f"/api/rbac/members/{owner_mem['id']}",
        json={"role": "viewer"},
        headers=owner_hdr,
    ).status_code == 422


# ---------------------------------------------------------------------------
# 6. SQC-1 Maker-Checker Self-Approval Block & Audit Trail
# ---------------------------------------------------------------------------

def test_sqc1_self_approval_block_and_audit_events(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "owner@firmF.in", "Owner F")

    c = client.post(
        "/api/practice/clients",
        json={"name": "Audit Client", "pan": "AAACF5555E"},
        headers=owner_hdr,
    ).json()
    cid = c["id"]

    # Add a Partner (different user) and a CA (preparer)
    client.post(
        "/api/rbac/members",
        json={
            "email": "partner@firmF.in",
            "name": "Senior Partner",
            "role": "partner",
            "password": "MemberPass123!",
            "client_ids": [cid],
        },
        headers=owner_hdr,
    )
    client.post(
        "/api/rbac/members",
        json={
            "email": "ca@firmF.in",
            "name": "Preparer CA",
            "role": "ca",
            "password": "MemberPass123!",
            "client_ids": [cid],
        },
        headers=owner_hdr,
    )
    _, partner_hdr = _login_headers(client, "partner@firmF.in", "MemberPass123!")
    _, ca_hdr = _login_headers(client, "ca@firmF.in", "MemberPass123!")

    # CA creates and prepares a task
    task = client.post(
        "/api/practice/tasks",
        json={"title": "Tax Audit 3CD", "client_id": cid, "client_name": "Audit Client"},
        headers=ca_hdr,
    ).json()
    tid = task["id"]
    assert client.patch(f"/api/practice/tasks/{tid}/transition", json={"target_status": "IN_PROGRESS"}, headers=ca_hdr).status_code == 200
    assert client.patch(f"/api/practice/tasks/{tid}/transition", json={"target_status": "PREPARED"}, headers=ca_hdr).status_code == 200
    assert client.patch(f"/api/practice/tasks/{tid}/transition", json={"target_status": "UNDER_REVIEW"}, headers=ca_hdr).status_code == 200

    # Same user (CA) attempts self-approval -> MUST be blocked with 403!
    self_app = client.patch(
        f"/api/practice/tasks/{tid}/transition",
        json={"target_status": "APPROVED"},
        headers=ca_hdr,
    )
    assert self_app.status_code == 403

    # Distinct Partner approves -> 200 OK
    p_app = client.patch(
        f"/api/practice/tasks/{tid}/transition",
        json={"target_status": "APPROVED", "notes": "Reviewed per SQC-1"},
        headers=partner_hdr,
    )
    assert p_app.status_code == 200, p_app.text

    # Workpaper signoff Maker-Checker
    wp = client.post(
        "/api/practice/workpapers",
        json={"title": "Cash Verification", "client_id": cid},
        headers=ca_hdr,
    ).json()
    assert client.patch(f"/api/practice/workpapers/{wp['id']}/submit", headers=ca_hdr).status_code == 200
    assert client.patch(f"/api/practice/workpapers/{wp['id']}/signoff", json={}, headers=ca_hdr).status_code == 403
    assert client.patch(f"/api/practice/workpapers/{wp['id']}/signoff", json={"notes": "OK"}, headers=partner_hdr).status_code == 200

    # UDIN + Practice Invoice + Receipt -> audit_events emitted
    assert client.post(
        "/api/practice/udin",
        json={"udin": "123456ABCDEF123456", "client_id": cid, "client_name": "Audit Client"},
        headers=partner_hdr,
    ).status_code == 200
    pinv = client.post(
        "/api/practice/finance/invoices",
        json={"client_id": cid, "client_name": "Audit Client", "amount": 25000},
        headers=owner_hdr,
    ).json()
    assert client.post(
        "/api/practice/finance/receipts",
        json={"invoice_id": pinv["id"], "amount": 25000},
        headers=owner_hdr,
    ).status_code == 200

    audits = asyncio.run(db.audit_events.find({}).to_list(None))
    actions = {a["action"] for a in audits}
    assert {
        "TASK_TRANSITIONED",
        "REVIEW_APPROVED",
        "UDIN_RECORDED",
        "PRACTICE_INVOICE_CREATED",
        "PRACTICE_RECEIPT_RECORDED",
    } <= actions


# ---------------------------------------------------------------------------
# 7. Session Revocation, JWT Claims, Access Logs, Profile Fix, Pilot & Portal
# ---------------------------------------------------------------------------

def test_session_revocation_jwt_claims_and_access_logs(offline_env):
    db, client = offline_env
    tok1, hdr1 = _register_and_headers(client, "session@firmG.in", "Session User")

    # Failed login logs LOGIN_FAILED
    bad_login = client.post("/api/login", json={"email": "session@firmG.in", "password": "WrongPassword!"})
    assert bad_login.status_code == 401

    # Successful login returns JWT with uid, org_id/role (when set), sub, ver
    tok2, hdr2 = _login_headers(client, "session@firmG.in", "SecurePass123!")
    claims = jwt.decode(tok2, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    assert claims["sub"] == "session@firmg.in"
    assert claims["uid"]
    assert "ver" in claims

    # Logout-all bumps token_version -> old tokens return 401, returned token works
    out_r = client.post("/api/auth/logout-all", headers=hdr2)
    assert out_r.status_code == 200, out_r.text
    new_tok = out_r.json()["access_token"]
    new_hdr = {"Authorization": f"Bearer {new_tok}"}

    assert client.get("/api/me", headers=hdr1).status_code == 401
    assert client.get("/api/me", headers=hdr2).status_code == 401
    assert client.get("/api/me", headers=new_hdr).status_code == 200

    # auth.revoke_user_sessions logs LOGOUT_ALL to access_logs
    me_doc = client.get("/api/me", headers=new_hdr).json()
    asyncio.run(auth_mod.revoke_user_sessions(db, ObjectId(me_doc["_id"]), email=me_doc["email"]))
    assert client.get("/api/me", headers=new_hdr).status_code == 401

    access_events = [a["event"] for a in asyncio.run(db.access_logs.find({}).to_list(None))]
    assert "LOGIN" in access_events
    assert "LOGIN_FAILED" in access_events
    assert "LOGOUT_ALL" in access_events


def test_practice_profile_objectid_pilot_org_and_portal_isolation(offline_env):
    db, client = offline_env
    _, owner_hdr = _register_and_headers(client, "prof@firmH.in", "Prof Owner")

    # Save practice profile -> stored with ObjectId user_id + organization_id and readable via GET
    save_r = client.post(
        "/api/practice/profile",
        json={"firm_name": "Mehta & Co", "firm_type": "partnership", "icai_frn": "012345N"},
        headers=owner_hdr,
    )
    assert save_r.status_code == 200, save_r.text
    prof_doc = asyncio.run(db.practice_profiles.find_one({"firm_name": "Mehta & Co"}))
    assert isinstance(prof_doc["user_id"], ObjectId)
    assert prof_doc.get("organization_id") is not None
    get_r = client.get("/api/practice/profile", headers=owner_hdr)
    assert get_r.status_code == 200 and get_r.json()["firm_name"] == "Mehta & Co"

    # Pilot register provisions Organization + firm_owner Membership + practice_profile
    pilot_r = client.post(
        "/api/pilot/register",
        json={
            "firm_name": "Pilot Chartered Accountants",
            "contact_name": "CA Pilot",
            "email": "pilot@firmP.in",
            "phone": "9876500000",
            "firm_type": "solo_ca",
            "office_location": "Mumbai",
            "password": "PilotPass123!",
        },
    )
    assert pilot_r.status_code == 200, pilot_r.text
    pilot_org_id = pilot_r.json()["organization_id"]
    assert pilot_org_id is not None
    pilot_user = asyncio.run(db.users.find_one({"email": "pilot@firmp.in"}))
    pilot_mem = asyncio.run(db.memberships.find_one({"user_id": pilot_user["_id"]}))
    assert pilot_mem["role"] == "firm_owner"
    assert str(pilot_mem["organization_id"]) == pilot_org_id

    # Portal dual-mode: unlinked client user gets 403, linked client sees only their client
    c_portal = client.post(
        "/api/practice/clients",
        json={"name": "Portal Co", "email": "portal_client@firmH.in", "pan": "AAACH6666F"},
        headers=owner_hdr,
    ).json()
    client.post(
        "/api/rbac/members",
        json={
            "email": "unlinked@firmH.in",
            "name": "Unlinked Client",
            "role": "client",
            "password": "MemberPass123!",
        },
        headers=owner_hdr,
    )
    _, unlinked_hdr = _login_headers(client, "unlinked@firmH.in", "MemberPass123!")
    assert client.get("/api/portal/dashboard", headers=unlinked_hdr).status_code == 403

    client.post(
        "/api/rbac/members",
        json={
            "email": "portal_client@firmH.in",
            "name": "Linked Client",
            "role": "client",
            "password": "MemberPass123!",
            "client_ids": [c_portal["id"]],
        },
        headers=owner_hdr,
    )
    _, linked_hdr = _login_headers(client, "portal_client@firmH.in", "MemberPass123!")
    pd = client.get("/api/portal/dashboard", headers=linked_hdr)
    assert pd.status_code == 200
    assert pd.json()["client_name"] == "Portal Co"


# ---------------------------------------------------------------------------
# 8. Vault Crypto & Backup/Restore Round-Trip Covering New Collections
# ---------------------------------------------------------------------------

def test_vault_crypto_encryption_and_prod_fail_closed(monkeypatch):
    monkeypatch.delenv("VAULT_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "development")

    ct = vault_crypto.encrypt_secret("PortalPass#2026")
    assert ct != "PortalPass#2026"
    assert vault_crypto.decrypt_secret(ct) == "PortalPass#2026"
    assert vault_crypto.mask_secret("PortalPass#2026") == "***********2026"

    # Reject raw private key / PKCS#12 material
    pem_prefix = "-----" + "BEGIN RSA PRIVATE KEY-----"
    for forbidden in (
        f"{pem_prefix}\nABC",
        "my_cert.pfx",
        "token.p12",
    ):
        with pytest.raises(ValueError, match="Raw private key material"):
            vault_crypto.encrypt_secret(forbidden)

    # Fail closed in production when VAULT_ENCRYPTION_KEY is absent
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(settings, "VAULT_ENCRYPTION_KEY", None, raising=False)
    with pytest.raises(RuntimeError, match="VAULT_ENCRYPTION_KEY is required in production"):
        vault_crypto.encrypt_secret("SecretInProd")


def test_backup_and_restore_roundtrip_new_collections(monkeypatch, tmp_path):
    from scripts import backup as bk_mod
    from scripts import restore as rs_mod

    # Verify new RBAC & Phase 2-10 collections are listed in backup.COLLECTIONS
    required_colls = {
        "organizations",
        "branches",
        "memberships",
        "client_assignments",
        "engagement_assignments",
        "access_logs",
        "practice_profiles",
        "notices",
        "dsc_vault",
        "billing_invoices",
        "api_keys",
        "webhooks",
    }
    assert required_colls <= set(bk_mod.COLLECTIONS)

    mock_client = mongomock.MongoClient()

    class _NonClosingClient:
        def __init__(self, *args, **kwargs):
            self._inner = mock_client

        def __getitem__(self, name):
            return self._inner[name]

        def close(self):
            pass

    monkeypatch.setattr("pymongo.MongoClient", _NonClosingClient)

    src_db = mock_client["tax_shield_src"]
    org_id = ObjectId()
    src_db["organizations"].insert_one({"_id": org_id, "name": "Backup Firm"})
    src_db["memberships"].insert_one({"_id": ObjectId(), "organization_id": org_id, "role": "firm_owner"})
    src_db["client_assignments"].insert_one({"_id": ObjectId(), "organization_id": org_id, "client_id": "c1"})
    src_db["access_logs"].insert_one({"_id": ObjectId(), "organization_id": org_id, "event": "LOGIN"})
    src_db["dsc_vault"].insert_one({"_id": ObjectId(), "organization_id": org_id, "label": "MCA Token"})

    out_dir = tmp_path / "backups"
    backend_root = tmp_path / "backend_root"
    backend_root.mkdir()
    dest = bk_mod.backup(
        "mongodb://localhost:27017",
        "tax_shield_src",
        out_dir,
        backend_root,
        seal_secret="test-seal-secret",
    )
    ver = bk_mod.verify(dest, secret="test-seal-secret")
    assert ver["ok"] is True
    assert ver["counts"]["organizations"]["actual"] == 1
    assert ver["counts"]["dsc_vault"]["actual"] == 1

    # Dry-run restore
    dry = rs_mod.restore(dest, "mongodb://localhost:27017", "tax_shield_restored", dry_run=True, secret="test-seal-secret")
    assert dry["dry_run"] is True
    assert dry["would_restore"]["organizations"] == 1

    # Isolated DB restore
    res = rs_mod.restore(dest, "mongodb://localhost:27017", "tax_shield_restored", dry_run=False, secret="test-seal-secret")
    assert res["dry_run"] is False
    dst_db = mock_client["tax_shield_restored"]
    assert dst_db["organizations"].count_documents({}) == 1
    assert dst_db["memberships"].count_documents({}) == 1
    assert dst_db["client_assignments"].count_documents({}) == 1
    assert dst_db["access_logs"].count_documents({}) == 1
    assert dst_db["dsc_vault"].count_documents({}) == 1
