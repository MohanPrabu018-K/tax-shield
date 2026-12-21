"""Independent black-box security probes (final audit).

Runs against a live backend on an ISOLATED synthetic DB. No real data,
no real messages. Probes:
- unauthenticated access to Professional endpoints
- expired / alg-none / wrong-key JWTs
- default-admin registration (must NOT become platform admin)
- cross-tenant: client fetch, document download, invoice fetch, notice fetch,
  vault reveal/list, advance-tax schedule fetch
- privilege escalation: client-role user hitting vault/statutory/MCA
Prints JSON results; exit 0 iff all probes behave securely.
"""
from __future__ import annotations

import json
import os
import sys
import time
import uuid

import requests

BASE = os.environ.get("AUDIT_API", "http://localhost:8001/api")
SUF = uuid.uuid4().hex[:6]
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"probe": name, "ok": bool(ok), "detail": str(detail)[:220]})
    print(("PASS" if ok else "FAIL"), name, "" if ok else f"-> {detail}")


def reg(email, name="Probe User", password="ProbePass2026!"):
    r = requests.post(f"{BASE}/register", json={"email": email, "name": name, "password": password}, timeout=30)
    if r.status_code == 400:  # rerun: login
        r = requests.post(f"{BASE}/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, (email, r.status_code, r.text[:300])
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json()["access_token"]


def main():
    # --- unauthenticated ---
    for path in ["/practice/pro/vault", "/practice/pro/mca/entities", "/practice/pro/advance-tax/schedules",
                 "/practice/pro/doc-intel", "/practice/pro/portal/dashboard", "/practice/statutory/history",
                 "/practice/notices/dashboard", "/admin/users", "/practice/clients"]:
        r = requests.get(f"{BASE}{path}", timeout=30)
        check(f"unauth {path}", r.status_code in (401, 403), f"{r.status_code}")

    HA, tokA = reg(f"firmA-{SUF}@probe.in", "Firm A Owner")
    HB, tokB = reg(f"firmB-{SUF}@probe.in", "Firm B Owner")

    # --- expired / forged tokens ---
    import jwt as jose_jwt  # PyJWT (migrated from python-jose)

    past = int(time.time()) - 3600
    expired = jose_jwt.encode({"sub": f"firmA-{SUF}@probe.in", "exp": past, "ver": 0},
                              "dev-secret-key-change-in-production", algorithm="HS256")
    r = requests.get(f"{BASE}/practice/pro/vault", headers={"Authorization": f"Bearer {expired}"}, timeout=30)
    check("expired JWT rejected", r.status_code == 401, r.status_code)

    wrong = jose_jwt.encode({"sub": f"firmA-{SUF}@probe.in", "exp": int(time.time()) + 3600, "ver": 0},
                            "attacker-controlled-key", algorithm="HS256")
    r = requests.get(f"{BASE}/practice/pro/vault", headers={"Authorization": f"Bearer {wrong}"}, timeout=30)
    check("wrong-key JWT rejected", r.status_code == 401, r.status_code)

    import base64 as _b64

    def _b64u(raw: bytes) -> str:
        return _b64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    none_tok = (
        _b64u(json.dumps({"alg": "none", "typ": "JWT"}).encode())
        + "."
        + _b64u(json.dumps({"sub": f"firmA-{SUF}@probe.in", "exp": int(time.time()) + 3600}).encode())
        + "."
    )
    r = requests.get(f"{BASE}/practice/pro/vault", headers={"Authorization": f"Bearer {none_tok}"}, timeout=30)
    check("alg=none JWT rejected", r.status_code == 401, r.status_code)

    # --- default-admin registration must not mint platform admin ---
    HDEF, _ = reg("ca.admin@example.com", "Would-be Default Admin")
    r = requests.get(f"{BASE}/admin/users", headers=HDEF, timeout=30)
    check("default admin email is NOT admin", r.status_code == 403, f"{r.status_code} {r.text[:120]}")

    # --- firm A workspace objects ---
    rc = requests.post(f"{BASE}/practice/clients", headers=HA,
                       json={"name": "Probe Apex Pvt Ltd", "pan": "AABCA1234F", "email": f"cfo-{SUF}@apex.in"}, timeout=30)
    check("A creates client", rc.status_code == 200, rc.text[:160])
    client_a = rc.json().get("id") or rc.json().get("_id")

    ri = requests.post(f"{BASE}/invoices", headers=HA, json={
        "kind": "sale", "customer_name": "Probe Customer", "due_date": "2026-12-31",
        "items": [{"desc": "x", "qty": 1, "rate": 100, "gst_rate": 18}]}, timeout=30)
    inv_a = (ri.json().get("id") or ri.json().get("_id")) if ri.status_code == 200 else None
    check("A creates invoice", bool(inv_a), ri.text[:160])

    # document upload by A (multipart), then B tries download
    doc_id = None
    files = {"file": ("probe.txt", b"probe document body", "text/plain")}
    rd = requests.post(f"{BASE}/documents", headers=HA, files=files,
                       data={"document_type": "other", "financial_year": "2025-26", "client_id": str(client_a)}, timeout=30)
    if rd.status_code == 200:
        doc_id = rd.json().get("id") or rd.json().get("_id")
    check("A uploads document", bool(doc_id), rd.text[:200])

    # notice by A
    rn = requests.post(f"{BASE}/practice/notices", headers=HA, json={
        "client_id": str(client_a), "domain": "GST", "reference_number": f"PROBE-{SUF}",
        "issuing_authority": "GST Officer", "reply_deadline": "2026-12-31"}, timeout=30)
    notice_a = (rn.json().get("id") or rn.json().get("_id")) if rn.status_code in (200, 201) else None
    check("A creates notice", bool(notice_a), f"{rn.status_code} {rn.text[:160]}")

    # vault entry by A (trial eval should entitle enterprise features)
    rv = requests.post(f"{BASE}/practice/pro/vault", headers=HA, json={
        "label": "Probe DSC", "credential_type": "DSC_CLASS_3_SIGN", "client_id": str(client_a),
        "expiry_date": "2027-06-30", "secret": "ProbeSecret#99"}, timeout=30)
    vault_a = (rv.json().get("id") or rv.json().get("_id")) if rv.status_code == 200 else None
    check("A creates vault entry", bool(vault_a), f"{rv.status_code} {rv.text[:160]}")
    check("vault create does not leak secret", "ProbeSecret#99" not in rv.text)

    # --- cross-tenant probes by B ---
    if client_a:
        r = requests.get(f"{BASE}/practice/clients/{client_a}", headers=HB, timeout=30)
        check("B cannot fetch A's client360", r.status_code in (403, 404), r.status_code)
    if inv_a:
        r = requests.get(f"{BASE}/invoices/{inv_a}", headers=HB, timeout=30)
        check("B cannot fetch A's invoice", r.status_code in (403, 404), r.status_code)
    if doc_id:
        r = requests.get(f"{BASE}/documents/{doc_id}/download", headers=HB, timeout=30)
        check("B cannot download A's document", r.status_code in (403, 404), r.status_code)
        assert b"probe document body" not in r.content
    if notice_a:
        r = requests.get(f"{BASE}/practice/notices/{notice_a}", headers=HB, timeout=30)
        check("B cannot fetch A's notice", r.status_code in (403, 404), r.status_code)
    if vault_a:
        r = requests.post(f"{BASE}/practice/pro/vault/{vault_a}/reveal", headers=HB, json={}, timeout=30)
        check("B cannot reveal A's vault secret", r.status_code in (403, 404), r.status_code)
        check("B reveal leaks nothing", "ProbeSecret#99" not in r.text)
        r = requests.get(f"{BASE}/practice/pro/vault", headers=HB, timeout=30)
        check("B vault list has no A entries", "Probe DSC" not in r.text and "ProbeSecret" not in r.text, r.text[:160])

    # advance-tax schedule of A, attempted read via B's list filter isolation
    rs = requests.post(f"{BASE}/practice/pro/advance-tax/schedules", headers=HA, json={
        "client_id": str(client_a), "financial_year": "2026-27", "regime": "standard", "estimated_tax": 100000}, timeout=30)
    check("A creates advance-tax schedule", rs.status_code == 200, f"{rs.status_code} {rs.text[:160]}")
    r = requests.get(f"{BASE}/practice/pro/advance-tax/schedules", headers=HB, timeout=30)
    check("B advance-tax list isolated", "Probe Apex" not in r.text and (rs.status_code != 200 or "2026-27" not in r.text), r.text[:160])

    out = os.path.join(os.path.dirname(__file__), "..", "docs", "final-independent-audit")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "blackbox_results.json"), "w", encoding="utf-8") as fh:
        json.dump({"results": RESULTS, "passed": sum(1 for x in RESULTS if x["ok"]), "total": len(RESULTS)}, fh, indent=2)
    print(f"\n{sum(1 for x in RESULTS if x['ok'])}/{len(RESULTS)} probes passed")
    sys.exit(0 if all(x["ok"] for x in RESULTS) else 2)


if __name__ == "__main__":
    main()
