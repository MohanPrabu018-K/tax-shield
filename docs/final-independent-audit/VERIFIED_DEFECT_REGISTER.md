# Verified Defect Register

## Fixed during this audit

### D-01 — P1 · Hardcoded default platform-admin emails
- **Evidence:** `config.py` default `ADMIN_EMAILS="ca.admin@example.com,admin@taxshield.internal"`; `_is_admin` (commerce_api) trusts that list; registration is open (no email verification) ⇒ anyone registering `ca.admin@example.com` becomes platform admin. Black-box first run: `GET /api/admin/users` with that account → **200**.
- **Root cause:** insecure shipped default in `Settings`.
- **Fix:** default `""` (explicit per-deployment env provisioning only); `.env.example` documents this. Regression tests: `test_security_hardening_audit.py` (default empty, default address grants nothing, explicit config still works). Black-box re-run with explicit audit admin env: default-admin probe → **403 PASS**. Live admin suites pass when server is provisioned with `ADMIN_EMAILS` explicitly (intended path).

### D-02 — P1 · Production SECRET_KEY fail-open
- **Evidence:** `SECRET_KEY` default `"dev-secret-key-change-in-production"` (public, in-repo) accepted when `APP_ENV=production`; JWTs forgeable by anyone.
- **Fix:** `enforce_production_secret()` in `config.py` — production requires ≥32-char non-default key, else startup refuses. Tests added (production default/short rejected, strong accepted, dev unaffected).

### D-03 — P2 · Backup omitted Phase-10 collections
- **Evidence:** `scripts/backup.py` COLLECTIONS lacked `portal_uploads`, `delivered_reports` (enumerated by scanning Professional routers' `db.*` usage).
- **Fix:** added both collections (restore shares the list); coverage regression test asserts every Professional-API collection is backed up. Rehearsal then passed end-to-end.

### D-04 — P1 (partially fixed) · Vulnerable backend dependency pins
- **Evidence:** `pip-audit` on original pins: python-multipart 0.0.6 (15 advisories), starlette 0.35.1/fastapi 0.109.0, python-jose 3.3.0, pymongo 4.6.1/motor 3.3.2, python-dotenv 1.0.0, pytest 7.4.4.
- **Fix applied & tested:** fastapi 0.115.12/starlette 0.46.2, motor 3.7.1/pymongo 4.20.3, python-jose 3.5.0, python-multipart 0.0.37, python-dotenv ≥1.1, pytest 9.2.0/pytest-asyncio 1.5.0. Full suite (212) + Playwright (23/23) re-passed on new pins.
- **Remaining:** starlette 0.46.2 advisories (PYSEC-2026-1941/1942/2280/2281/161/248/249) fixed in starlette ≥0.47.2/1.x — requires FastAPI upgrade beyond 0.115; starlette 1.x lazy `_IncludedRouter` breaks flat route introspection (verified by experiment) ⇒ compatibility pass needed before staging→production promotion.

### D-05 — P2 (partially fixed) · Frontend vulnerabilities
- **Evidence:** `npm audit`: 20 vulns (5 critical incl. `next` SSG cache poisoning, 2 high).
- **Fix:** `npm audit fix` (lockfile only, package.json unchanged) → 8 vulns (0 high). Build/tsc/Playwright re-verified.
- **Remaining:** 3 criticals in dev-only `mongodb-memory-server` chain (major-version bump; not production runtime).

## Documented, not fixed (P3 / residuals)

### D-06 — P3 · python-jose / ecdsa advisories without fix versions
PYSEC-2026-4298 (python-jose 3.5.0) and PYSEC-2026-1325 (ecdsa 0.19.2): no fixed version listed at audit time. Exposure limited: decode pins HS256; ecdsa path unused. Monitor upstream.

### D-07 — P3 · Route-count documentation drift
Prior deliverable claimed "307 routes"; independent count: 301 API route objects, 308 total incl. docs/static. Corrected in this audit's reports.

### Coverage gap closed (not a defect)
Vault MFA-policy reveal path had no direct test → added (`test_vault_reveal_mfa_policy_enforced`).

## Counts
P0: 0 · P1: 3 (D-01, D-02, D-04) · P2: 2 (D-03, D-05) · P3: 2 (D-06, D-07) · Fixed fully: D-01, D-02, D-03 · Fixed partially: D-04, D-05
