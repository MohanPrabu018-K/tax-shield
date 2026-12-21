"""Comprehensive Round-Trip & Adversarial Tests for Tally Companion (M4a).

Covers:
1. Strict YYYYMMDD date parsing (rejects 20240230, bad-date, empty)
2. XXE (<!DOCTYPE / <!ENTITY) & XML size (>10MB) & malformed XML & unsupported structure guards
3. Structured errors/warnings for missing DATE/VOUCHERTYPENAME, non-numeric AMOUNT, unbalanced Dr/Cr, missing ledgers
4. Custom ledger_mappings & voucher_type_mappings, COA upsert, `lines` compatibility with accounting.py
5. Full API round-trip:
   - Preview (PREVIEWED) -> Confirm (CONFIRMED) -> Trial Balance / P&L / BS visibility
   - Export Tally XML -> Re-import verification & duplicate detection
   - Reconciliation report (Tally XML vs TaxShield Trial Balance + honest Companion metadata)
   - Rollback failure recovery (ROLLED_BACK, journals removed, audit trail)
6. RBAC (viewer/client blocked, cross-client blocked) & Plan Gating (Starter import vs export)
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import database as db_mod
from app import saas_api, tally_api
from app.auth import get_current_active_user
from app.models import UserInDB
from app.tally_import import (
    MAX_TALLY_XML_BYTES,
    TALLY_XML_FORMAT_INFO,
    TallyImportResult,
    export_to_tally_xml,
    import_tally_xml,
    parse_tally_date,
    parse_tally_xml,
)

VALID_ROUNDTRIP_XML = """<ENVELOPE>
  <BODY>
    <DATA>
      <TALLYMESSAGE>
        <LEDGER NAME="HDFC Bank Current A/c">
          <PARENT>Bank Accounts</PARENT>
          <OPENINGBALANCE>0.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <LEDGER NAME="Acme Customer Pvt Ltd">
          <PARENT>Sundry Debtors</PARENT>
          <OPENINGBALANCE>0.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <LEDGER NAME="Software Consulting Revenue">
          <PARENT>Direct Incomes</PARENT>
          <OPENINGBALANCE>0.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <LEDGER NAME="Office Rent">
          <PARENT>Indirect Expenses</PARENT>
          <OPENINGBALANCE>0.00</OPENINGBALANCE>
        </LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER VCHTYPE="Sales" DATE="20261010">
          <VOUCHERNUMBER>SLS-101</VOUCHERNUMBER>
          <NARRATION>Consulting invoice to Acme Customer</NARRATION>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Acme Customer Pvt Ltd</LEDGERNAME>
            <AMOUNT>100000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Software Consulting Revenue</LEDGERNAME>
            <AMOUNT>-100000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER VCHTYPE="Payment" DATE="20261015">
          <VOUCHERNUMBER>PMT-201</VOUCHERNUMBER>
          <NARRATION>October rent paid via HDFC Bank</NARRATION>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Office Rent</LEDGERNAME>
            <AMOUNT>30000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>HDFC Bank Current A/c</LEDGERNAME>
            <AMOUNT>-30000.00</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
    </DATA>
  </BODY>
</ENVELOPE>"""


# ---------------------------------------------------------------------------
# 1. Pure Parser Unit Tests (Strict Date, XXE, Size, Errors, Mapping, Export)
# ---------------------------------------------------------------------------

def test_parse_tally_date_strict():
    assert parse_tally_date("20261015") == "2026-10-15"
    assert parse_tally_date(" 20240229 ") == "2024-02-29"  # 2024 is leap year

    for bad in ("20240230", "20230229", "20241301", "bad-date", "2026-10-15", "", "1234567"):
        with pytest.raises(ValueError):
            parse_tally_date(bad)


def test_xxe_size_malformed_and_unsupported_xml_rejected():
    xxe_xml = """<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<ENVELOPE><BODY><DATA><TALLYMESSAGE><LEDGER NAME="&xxe;"><PARENT>Cash-in-Hand</PARENT></LEDGER></TALLYMESSAGE></DATA></BODY></ENVELOPE>"""
    res_xxe = parse_tally_xml(xxe_xml)
    assert isinstance(res_xxe, TallyImportResult)
    assert res_xxe.is_valid is False
    assert any(e["code"] == "UNSAFE_XML_XXE" for e in res_xxe.errors)

    # Size > 10MB
    oversized = "<ENVELOPE>" + ("A" * (MAX_TALLY_XML_BYTES + 100)) + "</ENVELOPE>"
    res_big = parse_tally_xml(oversized)
    assert res_big.is_valid is False
    assert any(e["code"] == "XML_TOO_LARGE" for e in res_big.errors)

    # Malformed XML
    res_mal = parse_tally_xml("<ENVELOPE><BODY><UNCLOSED></ENVELOPE>")
    assert res_mal.is_valid is False
    assert any(e["code"] == "MALFORMED_XML" for e in res_mal.errors)

    # Unsupported root <ROOT>
    res_root = parse_tally_xml("<ROOT><ITEM>1</ITEM></ROOT>")
    assert res_root.is_valid is False
    assert any(e["code"] == "UNSUPPORTED_XML_STRUCTURE" for e in res_root.errors)

    # Empty <ENVELOPE> with no LEDGER or VOUCHER nodes
    res_empty_env = parse_tally_xml("<ENVELOPE><BODY><UNKNOWN/></BODY></ENVELOPE>")
    assert res_empty_env.is_valid is False
    assert any(e["code"] == "UNSUPPORTED_XML_STRUCTURE" for e in res_empty_env.errors)


def test_voucher_validation_errors_and_missing_ledgers():
    xml_with_errors = """<ENVELOPE>
  <BODY>
    <DATA>
      <TALLYMESSAGE>
        <LEDGER NAME="Bank A/c"><PARENT>Bank Accounts</PARENT></LEDGER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER VCHTYPE="Payment" DATE="20240230">
          <VOUCHERNUMBER>BAD-DATE-1</VOUCHERNUMBER>
          <ALLLEDGERENTRIES.LIST><LEDGERNAME>Bank A/c</LEDGERNAME><AMOUNT>-100</AMOUNT></ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST><LEDGERNAME>Unlisted Ledger</LEDGERNAME><AMOUNT>100</AMOUNT></ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER DATE="20261010">
          <VOUCHERNUMBER>NO-TYPE-1</VOUCHERNUMBER>
          <ALLLEDGERENTRIES.LIST><LEDGERNAME>Bank A/c</LEDGERNAME><AMOUNT>NOT_A_NUM</AMOUNT></ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST><LEDGERNAME>Bank A/c</LEDGERNAME><AMOUNT>-100</AMOUNT></ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
      <TALLYMESSAGE>
        <VOUCHER VCHTYPE="Journal">
          <VOUCHERNUMBER>NO-DATE-1</VOUCHERNUMBER>
          <ALLLEDGERENTRIES.LIST><LEDGERNAME>Bank A/c</LEDGERNAME><AMOUNT>500</AMOUNT></ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST><LEDGERNAME>Unlisted Ledger</LEDGERNAME><AMOUNT>-400</AMOUNT></ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>
    </DATA>
  </BODY>
</ENVELOPE>"""
    res_warn = parse_tally_xml(xml_with_errors, strict_ledgers=False)
    codes_warn = {e["code"] for e in res_warn.errors}
    assert "INVALID_DATE" in codes_warn
    assert "MISSING_VOUCHER_TYPE" in codes_warn
    assert "INVALID_AMOUNT" in codes_warn
    assert "MISSING_DATE" in codes_warn
    assert "UNBALANCED_VOUCHER" in codes_warn
    assert "Unlisted Ledger" in res_warn.missing_ledgers
    assert len(res_warn.valid_vouchers) == 0

    res_strict = parse_tally_xml(xml_with_errors, strict_ledgers=True)
    assert any(e["code"] == "MISSING_LEDGER" and e.get("ledger_name") == "Unlisted Ledger" for e in res_strict.errors)


def test_custom_mappings_and_export_both_schemas():
    planned = import_tally_xml(
        VALID_ROUNDTRIP_XML,
        client_id="c1",
        ledger_mappings={"Office Rent": "5500"},
        voucher_type_mappings={"Payment": "Bank Payment"},
    )
    res = planned["result"]
    assert res.is_valid
    assert len(res.valid_vouchers) == 2

    pmt = [v for v in res.valid_vouchers if v["voucher_number"] == "PMT-201"][0]
    assert pmt["voucher_type"] == "Bank Payment"
    rent_line = [ln for ln in pmt["lines"] if ln["ledger_name"] == "Office Rent"][0]
    assert rent_line["account_code"] == "5500"
    assert rent_line["debit"] == 30000.0

    # Export accounting.py `lines` schema with reverse mapping
    exported_xml = export_to_tally_xml(
        planned["journals_to_insert"],
        company_name="Acme Co",
        reverse_ledger_mappings={"5500": "Custom Tally Office Rent"},
    )
    assert "Custom Tally Office Rent" in exported_xml
    assert "<VOUCHERNUMBER>SLS-101</VOUCHERNUMBER>" in exported_xml
    assert "<VOUCHERTYPENAME>Bank Payment</VOUCHERTYPENAME>" in exported_xml

    # Re-parse exported XML cleanly
    reparsed = parse_tally_xml(exported_xml)
    assert reparsed.is_valid
    assert len(reparsed.valid_vouchers) == 2

    # Legacy `entries` fallback
    legacy_xml = export_to_tally_xml([
        {
            "voucher_type": "Journal",
            "voucher_number": "LEG-1",
            "date": "2026-10-01",
            "narration": "Legacy format",
            "entries": [
                {"ledger_name": "Cash", "debit": 100.0, "credit": 0.0},
                {"ledger_name": "Sales", "debit": 0.0, "credit": 100.0},
            ],
        }
    ])
    assert "<LEDGERNAME>Cash</LEDGERNAME>" in legacy_xml
    assert "<AMOUNT>-100.00</AMOUNT>" in legacy_xml


# ---------------------------------------------------------------------------
# 2. Full API Round-Trip, Trial Balance, Reconciliation, Rollback & Security
# ---------------------------------------------------------------------------

def _make_user(email: str, name: str) -> UserInDB:
    u = UserInDB(
        email=email,
        name=name,
        is_active=True,
        financial_year="2026-27",
        hashed_password="x",
    )
    u.id = ObjectId()
    return u


@pytest.fixture
def tally_test_env():
    mongo = AsyncMongoMockClient()
    mock_db = mongo["tax_shield_tally_roundtrip_test"]
    prev_db = db_mod.db.db
    db_mod.db.db = mock_db

    state = {"user": _make_user("partner@cafirm.in", "CA Partner")}

    app = FastAPI()
    app.include_router(tally_api.router)
    app.include_router(saas_api.router, prefix="/api")
    app.dependency_overrides[get_current_active_user] = lambda: state["user"]

    client = TestClient(app)
    yield client, mock_db, state
    db_mod.db.db = prev_db


async def _seed_org_and_client(db, user: UserInDB, *, role="firm_owner", plan="professional", client_name="Acme Corp"):
    org_id = ObjectId()
    await db.organizations.insert_one({
        "_id": org_id,
        "name": "Apex CA LLP",
        "plan": plan,
        "trial_ends_at": datetime.utcnow() + timedelta(days=14),
    })
    await db.memberships.insert_one({
        "organization_id": org_id,
        "user_id": user.id,
        "role": role,
        "active": True,
    })
    await db.subscriptions.insert_one({
        "user_id": user.id,
        "organization_id": org_id,
        "plan": plan,
        "status": "ACTIVE",
        "explicit_plan": True,
        "history": [],
    })
    cid = ObjectId()
    await db.clients.insert_one({
        "_id": cid,
        "organization_id": org_id,
        "user_id": user.id,
        "name": client_name,
        "status": "active",
    })
    return org_id, str(cid)


def test_full_tally_roundtrip_trial_balance_reconcile_and_rollback(tally_test_env):
    import asyncio

    client, mock_db, state = tally_test_env
    owner = state["user"]
    _, cid = asyncio.run(_seed_org_and_client(mock_db, owner, role="firm_owner", plan="professional"))

    # 1. Preview Tally XML
    r_prev = client.post("/api/practice/tally/preview", json={
        "client_id": cid,
        "xml_content": VALID_ROUNDTRIP_XML,
    })
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["status"] == "PREVIEWED"
    assert prev["ledgers_found"] == 4
    assert prev["valid_vouchers_count"] == 2
    assert prev["format_info"]["live_sync_claimed"] is False
    job_id = prev["job_id"]

    # 2. Confirm Import -> commits to db.accounts & db.journals (`lines`)
    r_conf = client.post("/api/practice/tally/confirm", json={
        "client_id": cid,
        "job_id": job_id,
    })
    assert r_conf.status_code == 200, r_conf.text
    conf = r_conf.json()
    assert conf["status"] == "CONFIRMED"
    assert conf["imported_journals_count"] == 2
    assert conf["upserted_accounts_count"] >= 4
    assert conf["trial_balance"]["balanced"] is True
    assert conf["trial_balance"]["total_debit"] == 130000.0
    assert conf["trial_balance"]["total_credit"] == 130000.0

    # Confirming same job again -> 409
    r_conf_again = client.post("/api/practice/tally/confirm", json={"client_id": cid, "job_id": job_id})
    assert r_conf_again.status_code == 409

    # 3. Verify Trial Balance, P&L, and Balance Sheet in accounting (saas_api) reflect imported journals!
    r_tb = client.get("/api/trial-balance")
    assert r_tb.status_code == 200
    tb = r_tb.json()
    assert tb["balanced"] is True
    assert tb["total_debit"] == 130000.0
    assert tb["total_credit"] == 130000.0

    r_pl = client.get("/api/reports/profit-loss")
    assert r_pl.status_code == 200
    pl = r_pl.json()
    assert pl["revenue"] == 100000.0
    assert pl["total_expenses"] == 30000.0
    assert pl["net_profit"] == 70000.0

    r_bs = client.get("/api/reports/balance-sheet")
    assert r_bs.status_code == 200
    assert r_bs.json()["balanced"] is True

    # 4. Export to Tally XML
    r_exp = client.post("/api/practice/tally/export", json={
        "client_id": cid,
        "include_masters": True,
    })
    assert r_exp.status_code == 200, r_exp.text
    exp = r_exp.json()
    assert exp["vouchers_count"] == 2
    exported_xml = exp["xml_content"]
    assert "<ENVELOPE>" in exported_xml
    assert "SLS-101" in exported_xml
    assert "PMT-201" in exported_xml

    # 5. Re-import exported XML -> duplicate detection prevents double counting!
    r_reprev = client.post("/api/practice/tally/preview", json={
        "client_id": cid,
        "xml_content": exported_xml,
    })
    assert r_reprev.status_code == 200
    reprev = r_reprev.json()
    assert reprev["vouchers_found"] == 2
    assert reprev["duplicate_count"] == 2
    assert reprev["valid_vouchers_count"] == 0

    r_reconf = client.post("/api/practice/tally/confirm", json={
        "client_id": cid,
        "job_id": reprev["job_id"],
    })
    assert r_reconf.status_code == 200
    assert r_reconf.json()["imported_journals_count"] == 0
    assert r_reconf.json()["skipped_duplicates"] == 2

    # 6. Reconciliation endpoint
    r_rec = client.get("/api/practice/tally/reconcile", params={"client_id": cid})
    assert r_rec.status_code == 200
    rec = r_rec.json()
    assert rec["reconciliation"]["reconciled"] is True
    assert rec["reconciliation"]["tally_total_debit"] == 130000.0
    assert rec["reconciliation"]["books_total_debit"] == 130000.0
    assert rec["format_info"]["live_sync_claimed"] is False

    # 7. Audit events & Job history
    r_jobs = client.get("/api/practice/tally/jobs", params={"client_id": cid})
    assert r_jobs.status_code == 200
    assert len(r_jobs.json()["jobs"]) >= 3  # import preview/confirm + export + re-import

    # 8. Rollback recovery removes imported journals & updates Trial Balance back to 0
    r_rb = client.post(f"/api/practice/tally/jobs/{job_id}/rollback")
    assert r_rb.status_code == 200, r_rb.text
    rb = r_rb.json()
    assert rb["status"] == "ROLLED_BACK"
    assert rb["removed_journals_count"] == 2

    r_tb_after = client.get("/api/trial-balance")
    assert r_tb_after.status_code == 200
    assert r_tb_after.json()["total_debit"] == 0.0

    # Verify audit events recorded
    async def _get_actions():
        ev = await mock_db.audit_events.find({}).to_list(None)
        return {e["action"] for e in ev}

    actions = asyncio.run(_get_actions())
    assert {"TALLY_IMPORT_CONFIRMED", "TALLY_XML_EXPORTED", "TALLY_IMPORT_ROLLED_BACK"} <= actions


def test_api_rejects_malformed_xxe_unsupported_and_strict_errors(tally_test_env):
    import asyncio

    client, mock_db, state = tally_test_env
    _, cid = asyncio.run(_seed_org_and_client(mock_db, state["user"], plan="professional"))

    # Malformed XML -> 422
    assert client.post("/api/practice/tally/preview", json={
        "client_id": cid, "xml_content": "<ENVELOPE><BROKEN>"
    }).status_code == 422

    # XXE -> 422
    assert client.post("/api/practice/tally/preview", json={
        "client_id": cid,
        "xml_content": '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><ENVELOPE><BODY/></ENVELOPE>',
    }).status_code == 422

    # Unsupported structure -> 422
    assert client.post("/api/practice/tally/preview", json={
        "client_id": cid, "xml_content": "<ROOT><VOUCHER/></ROOT>"
    }).status_code == 422

    # Strict missing ledger -> preview shows error, confirm rejects 422
    missing_ledger_xml = """<ENVELOPE><BODY><DATA><TALLYMESSAGE>
      <LEDGER NAME="Bank A/c"><PARENT>Bank Accounts</PARENT></LEDGER>
    </TALLYMESSAGE><TALLYMESSAGE>
      <VOUCHER VCHTYPE="Payment" DATE="20261015">
        <VOUCHERNUMBER>PMT-X1</VOUCHERNUMBER>
        <ALLLEDGERENTRIES.LIST><LEDGERNAME>Missing Vendor</LEDGERNAME><AMOUNT>1000</AMOUNT></ALLLEDGERENTRIES.LIST>
        <ALLLEDGERENTRIES.LIST><LEDGERNAME>Bank A/c</LEDGERNAME><AMOUNT>-1000</AMOUNT></ALLLEDGERENTRIES.LIST>
      </VOUCHER>
    </TALLYMESSAGE></DATA></BODY></ENVELOPE>"""
    r_prev = client.post("/api/practice/tally/preview", json={
        "client_id": cid, "xml_content": missing_ledger_xml, "strict_ledgers": True
    })
    assert r_prev.status_code == 200
    assert "Missing Vendor" in r_prev.json()["missing_ledgers"]
    assert client.post("/api/practice/tally/confirm", json={
        "client_id": cid, "job_id": r_prev.json()["job_id"], "strict_ledgers": True
    }).status_code == 422


def test_rbac_client_isolation_and_plan_gating(tally_test_env):
    import asyncio

    client, mock_db, state = tally_test_env
    owner = state["user"]
    org_id, cid = asyncio.run(_seed_org_and_client(mock_db, owner, role="firm_owner", plan="starter"))

    # Starter allows tally_import (preview), blocks tally_export (403)
    assert client.post("/api/practice/tally/preview", json={
        "client_id": cid, "xml_content": VALID_ROUNDTRIP_XML
    }).status_code == 200
    r_exp_denied = client.post("/api/practice/tally/export", json={"client_id": cid})
    assert r_exp_denied.status_code == 403
    assert r_exp_denied.json()["detail"]["error"] == "feature_not_entitled"

    # Viewer role gets 403 on tally endpoints
    viewer = _make_user("viewer@cafirm.in", "Viewer User")
    async def _add_viewer():
        await mock_db.memberships.insert_one({
            "organization_id": org_id, "user_id": viewer.id, "role": "viewer", "active": True
        })
    asyncio.run(_add_viewer())
    state["user"] = viewer
    assert client.post("/api/practice/tally/preview", json={
        "client_id": cid, "xml_content": VALID_ROUNDTRIP_XML
    }).status_code == 403

    # Accountant NOT assigned to cid gets 403 cross-client
    acc = _make_user("acc@cafirm.in", "Accountant")
    async def _add_acc():
        await mock_db.memberships.insert_one({
            "organization_id": org_id, "user_id": acc.id, "role": "accountant", "active": True
        })
    asyncio.run(_add_acc())
    state["user"] = acc
    assert client.get("/api/practice/tally/reconcile", params={"client_id": cid}).status_code == 403
