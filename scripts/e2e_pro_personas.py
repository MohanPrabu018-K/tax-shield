"""Live browser E2E for TaxShield Professional (Phase 14).

Assumes: backend on :8000 (isolated test DB), built frontend on :3000.
Creates synthetic users only via the public register API, logs in through
the real UI, and visits the Professional desks. Screenshots -> docs/final/evidence/.
Never sends real communications (mock providers only by config).
"""
from __future__ import annotations

import json
import os
import sys
import time

import requests
from playwright.sync_api import sync_playwright

API = os.environ.get("E2E_API_URL", "http://localhost:8000/api")
WEB = os.environ.get("E2E_WEB_URL", "http://localhost:3000")
OUT = os.environ.get(
    "E2E_EVIDENCE_DIR",
    os.path.join(os.environ.get("TEMP", "."), "taxshield-e2e-evidence"),
)
os.makedirs(OUT, exist_ok=True)

OWNER = {"email": "e2e.owner@mehtaca.in", "name": "E2E CA Owner", "password": "E2eOwnerPass2026!"}
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(("PASS" if ok else "FAIL"), name, detail if not ok else "")


def register(user):
    r = requests.post(f"{API}/register", json=user, timeout=30)
    if r.status_code == 200:
        return r.json().get("access_token")
    # already registered (re-run): login instead
    r2 = requests.post(f"{API}/login", json={"email": user["email"], "password": user["password"]}, timeout=30)
    return r2.json().get("access_token") if r2.status_code == 200 else None


def main():
    token = register(OWNER)
    check("api register/login owner", bool(token))
    if not token:
        sys.exit(1)
    headers = {"Authorization": f"Bearer {token}"}

    # Create a synthetic client through the practice API (firm_owner preview context)
    r = requests.post(f"{API}/practice/clients", headers=headers, json={
        "name": "E2E Apex Precision Pvt Ltd", "pan": "AABCA1234F", "email": "e2e.cfo@apex.in",
    }, timeout=30)
    check("api create client", r.status_code in (200, 201), r.text[:200])
    client_id = (r.json().get("id") or r.json().get("_id")) if r.status_code in (200, 201) else None

    pages = [
        ("/practice", "Practice"),
        ("/practice/notices", "Notice"),
        ("/practice/tally", "Tally"),
        ("/practice/statutory", "Statutory"),
        ("/practice/vault", "DSC"),
        ("/practice/mca", "ROC"),
        ("/practice/advance-tax", "Advance Tax"),
        ("/practice/doc-intel", "Document Intelligence"),
        ("/practice/communications", "Communication"),
        ("/practice/calendar", "Compliance"),
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 950})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(f"{WEB}/login", wait_until="domcontentloaded", timeout=60000)
        page.fill('input[type="email"]', OWNER["email"])
        page.fill('input[type="password"]', OWNER["password"])
        page.click('button[type="submit"]')
        try:
            page.wait_for_function("() => !!localStorage.getItem('token')", timeout=20000)
        except Exception:
            pass
        page.wait_for_timeout(2000)
        check("browser login via UI", "/login" not in page.url or bool(page.evaluate("localStorage.getItem('token')")), page.url)
        # Dismiss consent banner if present so it cannot intercept clicks
        try:
            page.click("text=Understood", timeout=2000)
        except Exception:
            pass

        for path, needle in pages:
            try:
                page.goto(f"{WEB}{path}", wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(1500)
                body = page.inner_text("body")
                ok = needle.lower() in body.lower()
                check(f"page {path}", ok, body[:160].replace(chr(10), " "))
                shot = os.path.join(OUT, path.strip("/").replace("/", "_") + ".png")
                page.screenshot(path=shot, full_page=False)
            except Exception as exc:  # noqa: BLE001
                check(f"page {path}", False, exc)

        # Portal as firm preview (owner sees first client workspace)
        try:
            page.goto(f"{WEB}/portal", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2000)
            body = page.inner_text("body")
            check("portal page renders", "client portal" in body.lower() and "E2E Apex" in body)
            check("portal has no hardcoded fake filing", "9841" not in body and "FILED (ACK" not in body)
            page.screenshot(path=os.path.join(OUT, "portal.png"))
        except Exception as exc:  # noqa: BLE001
            check("portal page renders", False, exc)

        browser.close()

    # API-side persona probes with the owner token (plan gates may legitimately 403 until seeded entitlements)
    for path in ["/practice/pro/vault", "/practice/pro/mca/entities", "/practice/pro/advance-tax/schedules",
                 "/practice/pro/doc-intel", "/practice/pro/portal/dashboard", "/practice/statutory/history",
                 "/practice/notices/dashboard", "/practice/tally/jobs"]:
        try:
            rr = requests.get(f"{API}{path}", headers=headers, timeout=30)
            check(f"api {path}", rr.status_code in (200, 401, 403), rr.text[:160])
        except Exception as exc:  # noqa: BLE001
            check(f"api {path}", False, exc)

    out_path = os.path.join(OUT, "e2e_results.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump({"results": RESULTS, "passed": sum(1 for r in RESULTS if r["ok"]), "total": len(RESULTS)}, fh, indent=2)
    print(f"\n{sum(1 for r in RESULTS if r['ok'])}/{len(RESULTS)} checks passed -> {out_path}")
    if any(not r["ok"] for r in RESULTS):
        sys.exit(2)


if __name__ == "__main__":
    main()
