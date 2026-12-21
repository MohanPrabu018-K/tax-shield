"""Comprehensive Offline Tests for Client Onboarding & Bulk Data Migration (M4b).

Covers:
1. Pure-Python CSV & XLSX template writers and readers (stdlib zipfile + ElementTree)
2. Custom field_mapping, PAN regex, GSTIN mod-36 checksum (app.gst.validate_gstin),
   TAN regex, CIN/LLPIN regex, boolean & services parsing
3. Duplicate detection (PAN, GSTIN, client_code, normalized name; intra-file & existing)
4. Full FastAPI TestClient + AsyncMongoMockClient workflows:
   - GET /template?format=csv & ?format=xlsx
   - XLSX round-trip upload -> preview -> confirm
   - Custom field_mapping upload & job re-preview
   - Strict non-overwrite guarantee: duplicate_policy="error" -> 409;
     skip_duplicates=True -> imports ONLY valid non-duplicate rows, existing doc untouched
   - Plan client cap enforcement (403 plan_limit_reached) & plan feature gating (403)
   - RBAC enforcement (accountant/viewer/client blocked 403 on bulk_import)
   - Migration history (GET /jobs) & CLIENT_BULK_IMPORTED audit_events
"""
from __future__ import annotations

import asyncio
import json
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import database as db_mod
from app import migration_api
from app.auth import get_current_active_user
from app.gst import _CHARSET
from app.migration import (
    CANONICAL_HEADERS,
    build_xlsx_bytes,
    generate_csv_template,
    generate_xlsx_template,
    parse_csv_bytes,
    parse_xlsx_bytes,
    validate_and_preview_rows,
)
from app.models import UserInDB


def _valid_gstin(prefix14: str) -> str:
    total = 0
    factor = 1
    for ch in prefix14:
        prod = _CHARSET.index(ch) * factor
        total += prod // 36 + prod % 36
        factor = 2 if factor == 1 else 1
    chk = _CHARSET[(36 - total % 36) % 36]
    return prefix14 + chk


def _make_user(email: str, name: str) -> UserInDB:
    u = UserInDB(
        email=email,
        name=name,
        is_active=True,
        financial_year="2025-26",
        hashed_password="x",
    )
    u.id = ObjectId()
    return u


@pytest.fixture
def migration_test_env():
    mongo = AsyncMongoMockClient()
    mock_db = mongo["tax_shield_migration_test"]
    prev_db = db_mod.db.db
    db_mod.db.db = mock_db

    state = {"user": _make_user("owner@cafirm.in", "CA Firm Owner")}

    app = FastAPI()
    app.include_router(migration_api.router)
    app.dependency_overrides[get_current_active_user] = lambda: state["user"]

    client = TestClient(app)
    yield client, mock_db, state
    db_mod.db.db = prev_db


async def _seed_org(db, user: UserInDB, *, role: str = "firm_owner", plan: str = "professional"):
    org_id = ObjectId()
    await db.organizations.insert_one(
        {
            "_id": org_id,
            "name": "Apex Tax LLP",
            "plan": plan,
            "trial_ends_at": datetime.utcnow() + timedelta(days=14),
        }
    )
    await db.memberships.insert_one(
        {
            "organization_id": org_id,
            "user_id": user.id,
            "role": role,
            "active": True,
        }
    )
    await db.subscriptions.insert_one(
        {
            "user_id": user.id,
            "organization_id": org_id,
            "plan": plan,
            "status": "ACTIVE",
            "explicit_plan": True,
            "history": [],
        }
    )
    return org_id


# ---------------------------------------------------------------------------
# 1. Pure Unit Tests (CSV/XLSX stdlib round-trip, validation, duplicates)
# ---------------------------------------------------------------------------

def test_csv_and_xlsx_template_roundtrip_and_sparse_cells():
    csv_bytes = generate_csv_template(include_sample=True)
    c_headers, c_rows = parse_csv_bytes(csv_bytes)
    assert c_headers == CANONICAL_HEADERS
    assert len(c_rows) == 2

    xlsx_bytes = generate_xlsx_template(include_sample=True)
    assert xlsx_bytes[:2] == b"PK"
    x_headers, x_rows = parse_xlsx_bytes(xlsx_bytes)
    assert x_headers == CANONICAL_HEADERS
    assert len(x_rows) == 2
    assert x_rows[0]["name"] == "Apex Precision Engineering Pvt Ltd"
    assert x_rows[1]["cin_llpin"] == ""

    # Previewing the sample template must yield 2 valid rows (mod-36 GSTINs valid!)
    prev = validate_and_preview_rows(x_rows, headers=x_headers)
    assert prev["valid_rows"] == 2
    assert prev["error_rows"] == 0
    assert prev["duplicate_rows"] == 0

    # Custom XLSX with empty middle column + explicit mapping test
    custom_xlsx = build_xlsx_bytes(
        [
            ["Client Legal Name", "Unused Notes", "PAN Number", "GSTIN No", "State"],
            ["Zenith Infra LLP", "", "AABFZ1122K", _valid_gstin("27AABFZ1122K1Z"), "Maharashtra"],
        ]
    )
    h2, r2 = parse_xlsx_bytes(custom_xlsx)
    prev2 = validate_and_preview_rows(
        r2,
        headers=h2,
        field_mapping={"Client Legal Name": "name", "Unused Notes": "__ignore__", "PAN Number": "pan", "GSTIN No": "gstin"},
    )
    assert prev2["valid_rows"] == 1
    assert prev2["rows"][0]["client"]["name"] == "Zenith Infra LLP"
    assert prev2["rows"][0]["client"]["pan"] == "AABFZ1122K"


def test_validation_and_intra_file_duplicates():
    bad_gstin_checksum = "27AABCU9603R1Z0"  # wrong mod-36 check digit
    rows = [
        {
            "name": "Valid Co",
            "entity_type": "pvt_ltd",
            "pan": "AABCV1234A",
            "gstin": _valid_gstin("27AABCV1234A1Z"),
            "tan": "MUMV12345A",
            "cin_llpin": "U72900MH2021PTC111222",
        },
        {
            "name": "Bad Tax IDs",
            "entity_type": "pvt_ltd",
            "pan": "INVALIDPAN",
            "gstin": bad_gstin_checksum,
            "tan": "12345BADTA",
            "cin_llpin": "NOTACIN",
        },
        {
            "name": "Duplicate PAN Co",
            "entity_type": "partnership",
            "pan": "AABCV1234A",  # intra-file dup of row 1
            "gstin": "",
            "tan": "",
        },
    ]
    res = validate_and_preview_rows(rows)
    assert res["total_rows"] == 3
    assert res["valid_rows"] == 1
    assert res["error_rows"] == 1
    assert res["duplicate_rows"] == 1

    err_fields = {e["field"] for e in res["rows"][1]["errors"]}
    assert {"pan", "gstin", "tan", "cin_llpin"} <= err_fields
    assert res["rows"][2]["status"] == "DUPLICATE"
    assert any("row 1" in r for r in res["rows"][2]["duplicate_reasons"])


def test_xxe_inside_xlsx_rejected():
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><worksheet/>',
        )
    with pytest.raises(ValueError, match="Unsafe XML"):
        parse_xlsx_bytes(buf.getvalue())


# ---------------------------------------------------------------------------
# 2. Full API Tests (Templates, XLSX Upload, Mapping, Duplicates, RBAC, Cap)
# ---------------------------------------------------------------------------

def test_template_downloads_and_xlsx_roundtrip_import(migration_test_env):
    client, mock_db, state = migration_test_env
    asyncio.run(_seed_org(mock_db, state["user"], plan="professional"))

    # CSV template download
    r_csv = client.get("/api/practice/migration/template", params={"format": "csv"})
    assert r_csv.status_code == 200
    assert "text/csv" in r_csv.headers["content-type"]
    assert "taxshield_client_import_template.csv" in r_csv.headers["content-disposition"]
    c_headers, c_rows = parse_csv_bytes(r_csv.content)
    assert c_headers == CANONICAL_HEADERS
    assert len(c_rows) == 2

    # XLSX template download
    r_xlsx = client.get("/api/practice/migration/template", params={"format": "xlsx"})
    assert r_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in r_xlsx.headers["content-type"]
    assert r_xlsx.content[:2] == b"PK"

    # Upload downloaded XLSX straight back to /preview
    r_prev = client.post(
        "/api/practice/migration/preview",
        files={
            "file": (
                "clients.xlsx",
                r_xlsx.content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["status"] == "PREVIEWED"
    assert prev["file_type"] == "xlsx"
    assert prev["total_rows"] == 2
    assert prev["valid_rows"] == 2
    assert prev["duplicate_rows"] == 0
    assert prev["error_rows"] == 0

    # Confirm import
    r_conf = client.post(
        "/api/practice/migration/confirm",
        json={"job_id": prev["job_id"], "duplicate_policy": "error"},
    )
    assert r_conf.status_code == 200, r_conf.text
    conf = r_conf.json()
    assert conf["status"] == "CONFIRMED"
    assert conf["created_count"] == 2
    assert conf["skipped_duplicates"] == 0
    assert conf["error_count"] == 0
    assert len(conf["created_client_ids"]) == 2

    # Double confirm rejected 409
    assert (
        client.post("/api/practice/migration/confirm", json={"job_id": prev["job_id"]}).status_code
        == 409
    )

    # Verify db.clients persisted with services, state, advance_tax_applicable, roc_applicable
    async def _check_db():
        docs = await mock_db.clients.find({}).to_list(None)
        jobs = await mock_db.migration_jobs.find({}).to_list(None)
        audits = await mock_db.audit_events.find({"action": "CLIENT_BULK_IMPORTED"}).to_list(None)
        return docs, jobs, audits

    docs, jobs, audits = asyncio.run(_check_db())
    assert len(docs) == 2
    apex = [d for d in docs if d["pan"] == "AABCU9603R"][0]
    assert apex["state"] == "Maharashtra"
    assert "GST-01" in apex["services"]
    assert apex["advance_tax_applicable"] is True
    assert apex["roc_applicable"] is True
    assert len(jobs) == 1
    assert jobs[0]["status"] == "CONFIRMED"
    assert len(audits) == 1
    assert audits[0]["meta"]["created_count"] == 2


def test_custom_field_mapping_and_invalid_ids_rejected(migration_test_env):
    client, mock_db, state = migration_test_env
    asyncio.run(_seed_org(mock_db, state["user"], plan="professional"))

    valid_g = _valid_gstin("27AAACD1234E1Z")
    csv_payload = (
        "Company Title,Tax PAN,GST Registration,Deductor TAN,Constitution\n"
        f"Delta Systems Pvt Ltd,AAACD1234E,{valid_g},MUMD12345E,pvt_ltd\n"
        "Broken Client,BADPAN123,27AAACD1234E1Z0,BADTAN,pvt_ltd\n"
    )
    mapping = {
        "Company Title": "name",
        "Tax PAN": "pan",
        "GST Registration": "gstin",
        "Deductor TAN": "tan",
        "Constitution": "entity_type",
    }

    r_prev = client.post(
        "/api/practice/migration/preview",
        files={"file": ("custom.csv", csv_payload.encode("utf-8"), "text/csv")},
        data={"field_mapping": json.dumps(mapping)},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["valid_rows"] == 1
    assert prev["error_rows"] == 1
    assert any(e["code"] == "INVALID_PAN" for e in prev["errors"])
    assert any(e["code"] == "INVALID_GSTIN" for e in prev["errors"])
    assert any(e["code"] == "INVALID_TAN" for e in prev["errors"])

    # Confirm imports ONLY the 1 valid row and skips the error row
    r_conf = client.post(
        "/api/practice/migration/confirm",
        json={"job_id": prev["job_id"], "duplicate_policy": "error"},
    )
    assert r_conf.status_code == 200
    conf = r_conf.json()
    assert conf["created_count"] == 1
    assert conf["error_count"] == 1


def test_duplicate_never_overwritten_409_and_skip_duplicates(migration_test_env):
    client, mock_db, state = migration_test_env
    org_id = asyncio.run(_seed_org(mock_db, state["user"], plan="professional"))

    existing_gstin = _valid_gstin("27AAACE5555F1Z")

    async def _seed_existing():
        eid = ObjectId()
        await mock_db.clients.insert_one(
            {
                "_id": eid,
                "organization_id": org_id,
                "user_id": state["user"].id,
                "name": "Existing Alpha Pvt Ltd",
                "client_code": "CLT-EXIST1",
                "entity_type": "pvt_ltd",
                "pan": "AAACE5555F",
                "gstin": existing_gstin,
                "email": "original@alpha.in",
                "phone": "9000011111",
                "custom_sentinel": "DO_NOT_OVERWRITE",
                "status": "active",
            }
        )
        return eid

    existing_id = asyncio.run(_seed_existing())

    new_gstin = _valid_gstin("29AAACN7777G1Z")
    csv_text = (
        "name,client_code,entity_type,pan,gstin,email,phone\n"
        f"Alpha Overwrite Attempt,CLT-NEW99,pvt_ltd,AAACE5555F,{existing_gstin},hacked@evil.in,9999999999\n"
        "Existing Alpha Pvt Ltd,CLT-DUPNAME,pvt_ltd,AAACX9999Z,,dupname@alpha.in,8888888888\n"
        f"Fresh Beta LLP,CLT-BETA1,llp,AAACN7777G,{new_gstin},hello@beta.in,9811122233\n"
    )

    r_prev = client.post(
        "/api/practice/migration/preview",
        json={"csv_text": csv_text, "filename": "dups.csv"},
    )
    assert r_prev.status_code == 200
    prev = r_prev.json()
    assert prev["total_rows"] == 3
    assert prev["valid_rows"] == 1
    assert prev["duplicate_rows"] == 2
    assert prev["error_rows"] == 0

    # 1. duplicate_policy="error" -> 409 Conflict
    r_err = client.post(
        "/api/practice/migration/confirm",
        json={"job_id": prev["job_id"], "duplicate_policy": "error"},
    )
    assert r_err.status_code == 409
    assert r_err.json()["detail"]["error"] == "duplicate_clients_detected"

    # 2. skip_duplicates=True -> imports ONLY Fresh Beta LLP; existing record untouched
    r_skip = client.post(
        "/api/practice/migration/confirm",
        json={"job_id": prev["job_id"], "skip_duplicates": True},
    )
    assert r_skip.status_code == 200, r_skip.text
    conf = r_skip.json()
    assert conf["created_count"] == 1
    assert conf["skipped_duplicates"] == 2

    async def _verify_existing_untouched():
        orig = await mock_db.clients.find_one({"_id": existing_id})
        total = await mock_db.clients.count_documents({})
        return orig, total

    orig, total = asyncio.run(_verify_existing_untouched())
    assert total == 2  # 1 existing + 1 new
    assert orig["name"] == "Existing Alpha Pvt Ltd"
    assert orig["email"] == "original@alpha.in"
    assert orig["phone"] == "9000011111"
    assert orig["custom_sentinel"] == "DO_NOT_OVERWRITE"

    # History endpoint returns job summary
    r_hist = client.get("/api/practice/migration/jobs")
    assert r_hist.status_code == 200
    jobs = r_hist.json()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["created_count"] == 1
    assert jobs[0]["skipped_duplicates"] == 2


def test_client_cap_plan_gating_and_rbac_enforcement(migration_test_env):
    client, mock_db, state = migration_test_env
    owner = state["user"]
    org_id = asyncio.run(_seed_org(mock_db, owner, role="firm_owner", plan="starter"))

    # 1. Starter plan lacks bulk_migration -> 403 feature_not_entitled
    r_starter = client.get("/api/practice/migration/template", params={"format": "csv"})
    assert r_starter.status_code == 403
    assert r_starter.json()["detail"]["error"] == "feature_not_entitled"

    # Upgrade org subscription to 'pro' / 'professional' and test client cap enforcement
    # Set up a 'business' / 'professional' plan with 200/250 clients and seed 249 existing clients
    async def _upgrade_and_near_cap():
        await mock_db.subscriptions.update_one(
            {"organization_id": org_id},
            {"$set": {"plan": "professional", "status": "ACTIVE"}},
        )
        # Seed 249 clients (professional limit is 250)
        bulk = [
            {"organization_id": org_id, "user_id": owner.id, "name": f"Seed Client {i}", "status": "active"}
            for i in range(249)
        ]
        await mock_db.clients.insert_many(bulk)

    asyncio.run(_upgrade_and_near_cap())

    # Batch of 2 valid clients would reach 251 > 250 -> 403 plan_limit_reached
    csv_two = (
        "name,entity_type,pan\n"
        "Cap Test One,individual,AABCT1001A\n"
        "Cap Test Two,individual,AABCT1002B\n"
    )
    r_prev = client.post("/api/practice/migration/preview", json={"csv_text": csv_two})
    assert r_prev.status_code == 200
    r_cap = client.post("/api/practice/migration/confirm", json={"job_id": r_prev.json()["job_id"]})
    assert r_cap.status_code == 403
    assert r_cap.json()["detail"]["error"] == "plan_limit_reached"

    # 2. RBAC: accountant, viewer, and client roles blocked 403 on bulk_import
    for blocked_role in ("accountant", "viewer", "client"):
        usr = _make_user(f"{blocked_role}@cafirm.in", blocked_role.title())

        async def _add_user(r=blocked_role, u=usr):
            await mock_db.memberships.insert_one(
                {"organization_id": org_id, "user_id": u.id, "role": r, "active": True}
            )

        asyncio.run(_add_user())
        state["user"] = usr
        res_prev = client.post("/api/practice/migration/preview", json={"csv_text": csv_two})
        assert res_prev.status_code == 403, f"Expected 403 for role {blocked_role}, got {res_prev.status_code}"
