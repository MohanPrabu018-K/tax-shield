"""Offline tests for Milestone M3b: Compliance Automation & Versioned Rules Registry.

Uses FastAPI TestClient + mongomock_motor AsyncMongoMockClient (zero external DB or network).
Verifies:
- Versioned compliance_rules registry seeding, provenance, SHA-256 checksum, draft/approve workflow
- Statutory rules across GST, TDS, ITR, ADVANCE_TAX, ROC, TAX_AUDIT for FY 2024-25 / 2025-26
- Client registration matching (gstin, tan, cin_llpin, tax_audit_applicable, entity_type, services)
- Idempotency (no duplicate tasks created on re-run)
- Effective-date filtering & DRAFT exclusion
- Calendar filtering (client, domain, FY, tax_period, status, overdue/upcoming)
- Completion evidence persistence & audit_events trail
- RBAC, cross-tenant/cross-client isolation, and SaaS plan gating
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import compliance as COMP
from app import compliance_api
from app import database as db_mod
from app.auth import get_current_active_user
from app.models import UserInDB


def _make_user(email: str, name: str, uid: ObjectId | None = None) -> UserInDB:
    u = UserInDB(
        email=email,
        name=name,
        is_active=True,
        financial_year="2024-25",
        hashed_password="x",
    )
    u.id = uid or ObjectId()
    return u


def _build_test_harness(monkeypatch):
    mongo_client = AsyncMongoMockClient()
    mock_db = mongo_client["tax_shield_compliance_test"]

    async def _get_mock_db():
        return mock_db

    # Patch db_mod.db.db AND get_database across modules that imported it directly
    monkeypatch.setattr(db_mod.db, "db", mock_db)
    monkeypatch.setattr(db_mod, "get_database", _get_mock_db)
    monkeypatch.setattr(compliance_api, "get_database", _get_mock_db)
    import app.rbac as rbac_mod
    monkeypatch.setattr(rbac_mod, "get_database", _get_mock_db)

    app = FastAPI()
    app.include_router(compliance_api.router)

    active_user_holder: dict[str, UserInDB] = {}

    async def _override_user():
        return active_user_holder["user"]

    app.dependency_overrides[get_current_active_user] = _override_user
    client = TestClient(app)
    return client, mock_db, active_user_holder


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if not asyncio.get_event_loop().is_closed() else asyncio.run(coro)


async def _setup_org_member(
    db,
    *,
    org_id: ObjectId,
    user: UserInDB,
    role: str = "firm_owner",
    plan: str = "starter",
    trial_days: int = 14,
):
    now = datetime.utcnow()
    await db.organizations.update_one(
        {"_id": org_id},
        {
            "$setOnInsert": {
                "_id": org_id,
                "name": f"Firm {str(org_id)[-4:]}",
                "plan": plan,
                "trial_ends_at": now + timedelta(days=trial_days),
                "created_at": now,
            }
        },
        upsert=True,
    )
    await db.memberships.update_one(
        {"organization_id": org_id, "user_id": user.id},
        {
            "$set": {
                "organization_id": org_id,
                "user_id": user.id,
                "role": role,
                "active": True,
                "created_at": now,
            }
        },
        upsert=True,
    )
    await db.subscriptions.update_one(
        {"user_id": user.id},
        {
            "$set": {
                "user_id": user.id,
                "organization_id": org_id,
                "plan": plan,
                "status": "ACTIVE",
                "explicit_plan": True,
                "history": [{"event": "activated", "plan": plan, "at": now}],
            }
        },
        upsert=True,
    )


def test_rules_registry_seeding_provenance_and_versioning(monkeypatch):
    client, db, holder = _build_test_harness(monkeypatch)
    owner = _make_user("owner@firm.in", "CA Firm Owner")
    staff = _make_user("junior@firm.in", "Junior Accountant")
    org_id = ObjectId()

    async def _seed():
        await _setup_org_member(db, org_id=org_id, user=owner, role="firm_owner")
        await _setup_org_member(db, org_id=org_id, user=staff, role="accountant")

    asyncio.run(_seed())
    holder["user"] = owner

    # 1. GET /rules seeds deterministic rules across all 6 statutory domains
    res = client.get("/api/practice/compliance/rules")
    assert res.status_code == 200
    data = res.json()
    rules = data["rules"]
    assert len(rules) >= 18
    domains = {r["domain"] for r in rules}
    assert domains == {"GST", "TDS", "ITR", "ADVANCE_TAX", "ROC", "TAX_AUDIT"}

    by_code = {r["rule_code"]: r for r in rules}
    assert by_code["GST_GSTR1_MONTHLY"]["due_day"] == 11
    assert by_code["GST_GSTR3B_MONTHLY"]["due_day"] == 20
    assert (by_code["GST_GSTR9_ANNUAL"]["fixed_month"], by_code["GST_GSTR9_ANNUAL"]["fixed_day"]) == (12, 31)
    assert by_code["TDS_CHALLAN_MONTHLY"]["due_day"] == 7
    assert (by_code["TDS_RETURN_Q1"]["fixed_month"], by_code["TDS_RETURN_Q1"]["fixed_day"]) == (7, 31)
    assert (by_code["TDS_RETURN_Q2"]["fixed_month"], by_code["TDS_RETURN_Q2"]["fixed_day"]) == (10, 31)
    assert (by_code["TDS_RETURN_Q3"]["fixed_month"], by_code["TDS_RETURN_Q3"]["fixed_day"]) == (1, 31)
    assert (by_code["TDS_RETURN_Q4"]["fixed_month"], by_code["TDS_RETURN_Q4"]["fixed_day"]) == (5, 31)
    assert (by_code["ITR_NON_AUDIT"]["fixed_month"], by_code["ITR_NON_AUDIT"]["fixed_day"]) == (7, 31)
    assert (by_code["ITR_AUDIT"]["fixed_month"], by_code["ITR_AUDIT"]["fixed_day"]) == (10, 31)
    assert (by_code["ITR_TRANSFER_PRICING"]["fixed_month"], by_code["ITR_TRANSFER_PRICING"]["fixed_day"]) == (11, 30)
    assert (by_code["ADV_TAX_Q1"]["fixed_month"], by_code["ADV_TAX_Q1"]["fixed_day"], by_code["ADV_TAX_Q1"]["installment_pct"]) == (6, 15, 15)
    assert (by_code["ADV_TAX_Q2"]["fixed_month"], by_code["ADV_TAX_Q2"]["fixed_day"], by_code["ADV_TAX_Q2"]["installment_pct"]) == (9, 15, 45)
    assert (by_code["ADV_TAX_Q3"]["fixed_month"], by_code["ADV_TAX_Q3"]["fixed_day"], by_code["ADV_TAX_Q3"]["installment_pct"]) == (12, 15, 75)
    assert (by_code["ADV_TAX_Q4"]["fixed_month"], by_code["ADV_TAX_Q4"]["fixed_day"], by_code["ADV_TAX_Q4"]["installment_pct"]) == (3, 15, 100)
    assert (by_code["ROC_AOC4"]["fixed_month"], by_code["ROC_AOC4"]["fixed_day"]) == (10, 29)
    assert (by_code["ROC_MGT7"]["fixed_month"], by_code["ROC_MGT7"]["fixed_day"]) == (11, 28)
    assert (by_code["ROC_DIR3_KYC"]["fixed_month"], by_code["ROC_DIR3_KYC"]["fixed_day"]) == (9, 30)
    assert (by_code["TAX_AUDIT_3CD"]["fixed_month"], by_code["TAX_AUDIT_3CD"]["fixed_day"]) == (9, 30)

    for r in rules:
        assert r["version"] == 1
        assert r["validation_status"] == "ACTIVE"
        assert r["effective_from"] == "2024-04-01"
        assert r["source_authority"]
        assert r["source_citation"]
        assert len(r["checksum"]) == 64

    # 2. Accountant cannot create or approve rules (403)
    holder["user"] = staff
    create_denied = client.post(
        "/api/practice/compliance/rules",
        json={
            "rule_code": "GST_GSTR1_MONTHLY",
            "domain": "GST",
            "title": "GSTR-1 Updated",
            "frequency": "monthly",
            "due_day": 12,
            "effective_from": "2025-04-01",
            "source_authority": "CBIC",
            "source_citation": "Notification 2025",
        },
    )
    assert create_denied.status_code == 403

    # 3. Owner creates v2 DRAFT rule -> then approves it to ACTIVE
    holder["user"] = owner
    create_ok = client.post(
        "/api/practice/compliance/rules",
        json={
            "rule_code": "GST_GSTR1_MONTHLY",
            "domain": "GST",
            "title": "GSTR-1 Outward Supplies Return (Updated 2025)",
            "frequency": "monthly",
            "registration_required": "gstin",
            "due_day": 13,
            "effective_from": "2026-04-01",
            "effective_until": "2027-03-31",
            "source_authority": "CBIC",
            "source_citation": "Notification No. 99/2025-CT",
            "required_documents": ["Sales Register"],
        },
    )
    assert create_ok.status_code == 200
    v2 = create_ok.json()["rule"]
    assert v2["version"] == 2
    assert v2["validation_status"] == "DRAFT"
    assert len(v2["checksum"]) == 64
    assert v2["checksum"] != by_code["GST_GSTR1_MONTHLY"]["checksum"]

    # Accountant cannot approve
    holder["user"] = staff
    app_denied = client.post(f"/api/practice/compliance/rules/{v2['id']}/approve", json={"status": "ACTIVE"})
    assert app_denied.status_code == 403

    # Owner approves v2 -> ACTIVE
    holder["user"] = owner
    app_ok = client.post(f"/api/practice/compliance/rules/{v2['id']}/approve", json={"status": "ACTIVE"})
    assert app_ok.status_code == 200
    assert app_ok.json()["rule"]["validation_status"] == "ACTIVE"
    assert app_ok.json()["rule"]["approved_by"] == owner.email


def test_registration_matching_idempotency_and_due_dates(monkeypatch):
    client, db, holder = _build_test_harness(monkeypatch)
    owner = _make_user("partner@firm.in", "Managing Partner")
    org_id = ObjectId()

    corp_id = ObjectId()
    ind_id = ObjectId()

    async def _seed():
        await _setup_org_member(db, org_id=org_id, user=owner, role="managing_partner")
        await db.clients.insert_many([
            {
                "_id": corp_id,
                "organization_id": org_id,
                "user_id": owner.id,
                "name": "Apex Manufacturing Pvt Ltd",
                "entity_type": "pvt_ltd",
                "pan": "AABCA1234B",
                "gstin": "27AABCA1234B1Z5",
                "tan": "MUMA12345B",
                "cin_llpin": "U29100MH2018PTC123456",
                "tax_audit_applicable": True,
                "tds_applicable": True,
                "gst_frequency": "monthly",
                "assigned_accountant": "Rahul Verma",
                "responsible_partner": "CA Partner",
                "status": "active",
            },
            {
                "_id": ind_id,
                "organization_id": org_id,
                "user_id": owner.id,
                "name": "Dr. Priya Nair",
                "entity_type": "individual",
                "pan": "ABCPN9876K",
                "gstin": "",
                "tan": "",
                "cin_llpin": "",
                "tax_audit_applicable": False,
                "tds_applicable": False,
                "gst_frequency": "none",
                "assigned_accountant": "Neha Shah",
                "responsible_partner": "CA Partner",
                "status": "active",
            },
        ])

    asyncio.run(_seed())
    holder["user"] = owner

    # 1. Generate monthly tasks for 2024-11 (FY 2024-25) across all org clients
    res_m = client.post(
        "/api/practice/compliance/generate",
        json={"financial_year": "2024-25", "tax_period": "2024-11"},
    )
    assert res_m.status_code == 200
    body_m = res_m.json()
    assert body_m["clients_evaluated"] == 2
    # Corp gets GSTR-1 (2024-12-11), GSTR-3B (2024-12-20), TDS Challan (2024-12-07). Individual gets 0 monthly tasks.
    assert body_m["created_count"] == 3
    m_tasks = {t["rule_code"]: t for t in body_m["tasks"]}
    assert set(m_tasks.keys()) == {"GST_GSTR1_MONTHLY", "GST_GSTR3B_MONTHLY", "TDS_CHALLAN_MONTHLY"}
    assert m_tasks["GST_GSTR1_MONTHLY"]["due_date"] == "2024-12-11"
    assert m_tasks["GST_GSTR3B_MONTHLY"]["due_date"] == "2024-12-20"
    assert m_tasks["TDS_CHALLAN_MONTHLY"]["due_date"] == "2024-12-07"
    assert all(t["client_id"] == str(corp_id) for t in body_m["tasks"])

    # 2. Idempotency check: re-running same FY + period creates 0 tasks
    res_dup = client.post(
        "/api/practice/compliance/generate",
        json={"financial_year": "2024-25", "tax_period": "2024-11"},
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["created_count"] == 0
    assert res_dup.json()["skipped_existing"] == 3

    # 3. Generate ANNUAL tasks for FY 2024-25 (includes annual + quarterly TDS + Advance Tax)
    res_a = client.post(
        "/api/practice/compliance/generate",
        json={"financial_year": "2024-25", "tax_period": "ANNUAL"},
    )
    assert res_a.status_code == 200
    a_tasks = res_a.json()["tasks"]

    corp_codes = {t["rule_code"]: t for t in a_tasks if t["client_id"] == str(corp_id)}
    ind_codes = {t["rule_code"]: t for t in a_tasks if t["client_id"] == str(ind_id)}

    # Corp must have: GST_GSTR9_ANNUAL, TDS Q1-Q4, ITR_AUDIT, ADV_TAX Q1-Q4, ROC_AOC4, ROC_MGT7, ROC_DIR3_KYC, TAX_AUDIT_3CD
    assert {
        "GST_GSTR9_ANNUAL",
        "TDS_RETURN_Q1", "TDS_RETURN_Q2", "TDS_RETURN_Q3", "TDS_RETURN_Q4",
        "ITR_AUDIT",
        "ADV_TAX_Q1", "ADV_TAX_Q2", "ADV_TAX_Q3", "ADV_TAX_Q4",
        "ROC_AOC4", "ROC_MGT7", "ROC_DIR3_KYC",
        "TAX_AUDIT_3CD",
    } <= set(corp_codes.keys())
    assert "ITR_NON_AUDIT" not in corp_codes

    assert corp_codes["GST_GSTR9_ANNUAL"]["due_date"] == "2025-12-31"
    assert corp_codes["TDS_RETURN_Q1"]["due_date"] == "2024-07-31"
    assert corp_codes["TDS_RETURN_Q2"]["due_date"] == "2024-10-31"
    assert corp_codes["TDS_RETURN_Q3"]["due_date"] == "2025-01-31"
    assert corp_codes["TDS_RETURN_Q4"]["due_date"] == "2025-05-31"
    assert corp_codes["ITR_AUDIT"]["due_date"] == "2025-10-31"
    assert corp_codes["ADV_TAX_Q1"]["due_date"] == "2024-06-15"
    assert corp_codes["ADV_TAX_Q2"]["due_date"] == "2024-09-15"
    assert corp_codes["ADV_TAX_Q3"]["due_date"] == "2024-12-15"
    assert corp_codes["ADV_TAX_Q4"]["due_date"] == "2025-03-15"
    assert corp_codes["ROC_AOC4"]["due_date"] == "2025-10-29"
    assert corp_codes["ROC_MGT7"]["due_date"] == "2025-11-28"
    assert corp_codes["ROC_DIR3_KYC"]["due_date"] == "2025-09-30"
    assert corp_codes["TAX_AUDIT_3CD"]["due_date"] == "2025-09-30"

    # Individual non-audit gets ITR_NON_AUDIT (Jul 31) + ADV_TAX Q1-Q4, NO GST/TDS/ROC/Tax Audit
    assert set(ind_codes.keys()) == {"ITR_NON_AUDIT", "ADV_TAX_Q1", "ADV_TAX_Q2", "ADV_TAX_Q3", "ADV_TAX_Q4"}
    assert ind_codes["ITR_NON_AUDIT"]["due_date"] == "2025-07-31"

    # Re-run ANNUAL -> 0 created
    res_a2 = client.post(
        "/api/practice/compliance/generate",
        json={"financial_year": "2024-25", "tax_period": "ANNUAL"},
    )
    assert res_a2.status_code == 200
    assert res_a2.json()["created_count"] == 0


def test_effective_date_filtering_and_draft_exclusion(monkeypatch):
    client, db, holder = _build_test_harness(monkeypatch)
    owner = _make_user("ca@firm.in", "CA")
    org_id = ObjectId()
    cid = ObjectId()

    async def _seed():
        await _setup_org_member(db, org_id=org_id, user=owner, role="firm_owner")
        await COMP.seed_compliance_rules(db)
        # Restrict v1 GST_GSTR1_MONTHLY to FY 2024-25 only
        await db.compliance_rules.update_one(
            {"rule_code": "GST_GSTR1_MONTHLY", "version": 1},
            {"$set": {"effective_until": "2025-03-31"}},
        )
        await db.clients.insert_one({
            "_id": cid,
            "organization_id": org_id,
            "user_id": owner.id,
            "name": "Horizon Traders",
            "entity_type": "proprietorship",
            "gstin": "27AABCH1234D1Z5",
            "gst_frequency": "monthly",
            "status": "active",
        })

    asyncio.run(_seed())
    holder["user"] = owner

    # Create v2 of GST_GSTR1_MONTHLY effective 2025-04-01 -> 2026-03-31 with due_day=12 as DRAFT
    r_create = client.post(
        "/api/practice/compliance/rules",
        json={
            "rule_code": "GST_GSTR1_MONTHLY",
            "domain": "GST",
            "title": "GSTR-1 Outward Supplies (FY25-26 Revised)",
            "frequency": "monthly",
            "registration_required": "gstin",
            "due_day": 12,
            "effective_from": "2025-04-01",
            "effective_until": "2026-03-31",
            "source_authority": "CBIC",
            "source_citation": "Notification 01/2025-CT",
        },
    )
    assert r_create.status_code == 200
    v2_id = r_create.json()["rule"]["id"]

    # While v2 is DRAFT, generating for 2025-05 should NOT pick up v2 (and v1 ended 2025-03-31)
    g_draft = client.post(
        "/api/practice/compliance/generate",
        json={"client_id": str(cid), "financial_year": "2025-26", "tax_period": "2025-05"},
    )
    assert g_draft.status_code == 200
    draft_codes = {t["rule_code"] for t in g_draft.json()["tasks"]}
    assert "GST_GSTR1_MONTHLY" not in draft_codes

    # Approve v2 -> ACTIVE
    r_app = client.post(f"/api/practice/compliance/rules/{v2_id}/approve", json={"status": "ACTIVE"})
    assert r_app.status_code == 200

    # Now generate for 2025-05 (picks v2, due_date 2025-06-12) and for 2024-11 (picks v1, due_date 2024-12-11)
    g_fy25 = client.post(
        "/api/practice/compliance/generate",
        json={"client_id": str(cid), "financial_year": "2025-26", "tax_period": "2025-05"},
    )
    assert g_fy25.status_code == 200
    gstr1_v2 = [t for t in g_fy25.json()["tasks"] if t["rule_code"] == "GST_GSTR1_MONTHLY"]
    assert len(gstr1_v2) == 1
    assert gstr1_v2[0]["rule_version"] == 2
    assert gstr1_v2[0]["due_date"] == "2025-06-12"

    g_fy24 = client.post(
        "/api/practice/compliance/generate",
        json={"client_id": str(cid), "financial_year": "2024-25", "tax_period": "2024-11"},
    )
    assert g_fy24.status_code == 200
    gstr1_v1 = [t for t in g_fy24.json()["tasks"] if t["rule_code"] == "GST_GSTR1_MONTHLY"]
    assert len(gstr1_v1) == 1
    assert gstr1_v1[0]["rule_version"] == 1
    assert gstr1_v1[0]["due_date"] == "2024-12-11"


def test_calendar_filters_evidence_persistence_and_security(monkeypatch):
    client, db, holder = _build_test_harness(monkeypatch)
    owner_a = _make_user("owner_a@firma.in", "Owner A")
    owner_b = _make_user("owner_b@firmb.in", "Owner B")
    org_a = ObjectId()
    org_b = ObjectId()
    cid_a = ObjectId()

    async def _seed():
        await _setup_org_member(db, org_id=org_a, user=owner_a, role="firm_owner", plan="starter")
        await _setup_org_member(db, org_id=org_b, user=owner_b, role="firm_owner", plan="starter")
        await db.clients.insert_one({
            "_id": cid_a,
            "organization_id": org_a,
            "user_id": owner_a.id,
            "name": "Alpha Logistics Pvt Ltd",
            "entity_type": "pvt_ltd",
            "gstin": "27AABCA9999E1Z5",
            "tan": "MUMA99999E",
            "gst_frequency": "monthly",
            "status": "active",
        })

    asyncio.run(_seed())
    holder["user"] = owner_a

    # Generate tasks for 2024-11
    gen = client.post(
        "/api/practice/compliance/generate",
        json={"client_id": str(cid_a), "financial_year": "2024-25", "tax_period": "2024-11"},
    )
    assert gen.status_code == 200
    tasks = gen.json()["tasks"]
    assert len(tasks) == 3

    # Filter calendar by domain=GST
    cal_gst = client.get(f"/api/practice/compliance/calendar?client_id={cid_a}&domain=GST&financial_year=2024-25")
    assert cal_gst.status_code == 200
    gst_items = cal_gst.json()["items"]
    assert len(gst_items) == 2
    assert all(i["compliance_type"] == "GST" for i in gst_items)

    # Filter overdue (2024-12-11 / 2024-12-20 are before today 2026+)
    cal_overdue = client.get(f"/api/practice/compliance/calendar?due_window=overdue")
    assert cal_overdue.status_code == 200
    assert cal_overdue.json()["summary"]["overdue"] >= 2

    target_task_id = gst_items[0]["id"]

    # Attach completion evidence & mark completed
    ev_res = client.patch(
        f"/api/practice/compliance/items/{target_task_id}/evidence",
        json={
            "ack_reference": "ARN-AA271124009876",
            "filing_date": "2024-12-10",
            "notes": "Filed on GST portal after 2B verification",
            "attachments": [{"filename": "GSTR1_Nov2024_ARN.pdf"}],
            "required_documents": [
                {"name": "Sales Register / Tax Invoices", "attached": True},
            ],
            "mark_completed": True,
        },
    )
    assert ev_res.status_code == 200
    updated_task = ev_res.json()["task"]
    assert updated_task["status"] == "COMPLETED"
    assert updated_task["completion_evidence"]["ack_reference"] == "ARN-AA271124009876"
    assert updated_task["completion_evidence"]["filing_date"] == "2024-12-10"
    assert len(updated_task["completion_evidence"]["attachments"]) == 1
    assert any(d["name"] == "Sales Register / Tax Invoices" and d["attached"] for d in updated_task["required_documents"])

    # Record reminder into reminder_history
    rem_res = client.post(
        f"/api/practice/compliance/items/{target_task_id}/remind",
        json={"channel": "email", "message": "Please share pending sales invoices"},
    )
    assert rem_res.status_code == 200
    assert len(rem_res.json()["task"]["reminder_history"]) == 1

    # Verify reload from GET /calendar reflects persisted evidence & status
    cal_done = client.get(f"/api/practice/compliance/calendar?status=COMPLETED&client_id={cid_a}")
    assert cal_done.status_code == 200
    assert len(cal_done.json()["items"]) == 1
    assert cal_done.json()["items"][0]["completion_evidence"]["ack_reference"] == "ARN-AA271124009876"

    # Verify audit_events logged
    async def _check_audit():
        ev = await db.audit_events.find_one({"action": "COMPLIANCE_EVIDENCE_ATTACHED", "object": f"task:{target_task_id}"})
        assert ev is not None
        assert ev["meta"]["ack_reference"] == "ARN-AA271124009876"

    asyncio.run(_check_audit())

    # Cross-tenant isolation: Firm B cannot view Firm A's client calendar or attach evidence
    holder["user"] = owner_b
    cross_cal = client.get(f"/api/practice/compliance/calendar?client_id={cid_a}")
    assert cross_cal.status_code == 403

    cross_ev = client.patch(
        f"/api/practice/compliance/items/{target_task_id}/evidence",
        json={"ack_reference": "HACK"},
    )
    assert cross_ev.status_code == 403

    # Plan gating: downgrade Firm B to free -> 403 feature_not_entitled
    async def _downgrade_b():
        await db.subscriptions.update_one(
            {"user_id": owner_b.id},
            {"$set": {"plan": "free", "status": "ACTIVE", "explicit_plan": True}},
        )

    asyncio.run(_downgrade_b())
    gated = client.get("/api/practice/compliance/calendar")
    assert gated.status_code == 403
    assert gated.json()["detail"]["error"] == "feature_not_entitled"


def test_services_filter_llp_tp_and_client_acl(monkeypatch):
    client, db, holder = _build_test_harness(monkeypatch)
    owner = _make_user("owner_s@firm.in", "Owner")
    staff = _make_user("staff_s@firm.in", "Assigned Staff")
    org_id = ObjectId()
    llp_id = ObjectId()
    tp_corp_id = ObjectId()

    async def _seed():
        await _setup_org_member(db, org_id=org_id, user=owner, role="firm_owner")
        await _setup_org_member(db, org_id=org_id, user=staff, role="accountant")
        await db.clients.insert_many([
            {
                "_id": llp_id,
                "organization_id": org_id,
                "user_id": owner.id,
                "name": "Verma Advisory LLP",
                "entity_type": "llp",
                "gstin": "27AABCV1111F1Z5",
                "tan": "MUMV11111F",
                "cin_llpin": "AAA-1234",
                "services": ["GST", "ROC"],
                "status": "active",
            },
            {
                "_id": tp_corp_id,
                "organization_id": org_id,
                "user_id": owner.id,
                "name": "Global Tech India Pvt Ltd",
                "entity_type": "pvt_ltd",
                "tax_audit_applicable": True,
                "transfer_pricing_applicable": True,
                "status": "active",
            },
        ])
        # Assign staff only to llp_id
        await db.client_assignments.insert_one({
            "organization_id": org_id,
            "client_id": str(llp_id),
            "user_id": staff.id,
        })

    asyncio.run(_seed())
    holder["user"] = owner

    # LLP with services=["GST", "ROC"] gets GST_GSTR9_ANNUAL + ROC_DIR3_KYC (no TDS, no AOC4/MGT7)
    gen_llp = client.post(
        "/api/practice/compliance/generate",
        json={"client_id": str(llp_id), "financial_year": "2024-25", "tax_period": "ANNUAL"},
    )
    assert gen_llp.status_code == 200
    llp_codes = {t["rule_code"] for t in gen_llp.json()["tasks"]}
    assert llp_codes == {"GST_GSTR9_ANNUAL", "ROC_DIR3_KYC"}

    # TP corp gets ITR_TRANSFER_PRICING (2025-11-30)
    gen_tp = client.post(
        "/api/practice/compliance/generate",
        json={"client_id": str(tp_corp_id), "financial_year": "2024-25", "tax_period": "ANNUAL"},
    )
    assert gen_tp.status_code == 200
    tp_tasks = {t["rule_code"]: t for t in gen_tp.json()["tasks"]}
    assert "ITR_TRANSFER_PRICING" in tp_tasks
    assert tp_tasks["ITR_TRANSFER_PRICING"]["due_date"] == "2025-11-30"

    # Assigned staff can view llp_id calendar, but gets 403 for unassigned tp_corp_id
    holder["user"] = staff
    ok_staff = client.get(f"/api/practice/compliance/calendar?client_id={llp_id}")
    assert ok_staff.status_code == 200
    assert len(ok_staff.json()["items"]) == 2

    denied_staff = client.get(f"/api/practice/compliance/calendar?client_id={tp_corp_id}")
    assert denied_staff.status_code == 403

