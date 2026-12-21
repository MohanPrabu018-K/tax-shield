# Dependency & Secrets Audit

## Backend (`pip-audit -r requirements.txt`)
**Before:** 8 vulnerable packages incl. python-multipart 0.0.6 (many upload-parsing CVEs), python-jose 3.3.0, pymongo 4.6.1/motor 3.3.2, python-dotenv 1.0.0, starlette 0.35.1/fastapi 0.109.0.
**After (tested pins):** fastapi 0.115.12 + starlette 0.46.2, motor 3.7.1 + pymongo 4.20.3, python-jose 3.5.0, python-multipart 0.0.37, python-dotenv ≥1.1, pytest 9.2.0/pytest-asyncio 1.5.0 → full suite (212) + Playwright re-passed.
**Residual:** starlette 0.46.2 advisories (fixed ≥0.47.2…1.3.x) need a FastAPI upgrade pass (starlette 1.x lazy routers change route introspection — compatibility work); python-jose PYSEC-2026-4298 and ecdsa PYSEC-2026-1325 have no fix version in the audit DB (HS256-only decoding in `auth.py` limits jose exposure; ecdsa path unused).

## Frontend (`npm audit`)
**Before:** 20 vulnerabilities (5 critical, 2 high, 13 moderate). `npm audit fix` (lockfile-only) → **8** (0 high, 3 critical). Fixed incl. `next` SSG/ISR cache-poisoning critical. Remaining criticals: mongodb-memory-server chain (dev/test tooling, major-bump fix) — not in production runtime path.

## Secrets & config
- **Fixed D-01:** hardcoded default `ADMIN_EMAILS` (anyone registering `ca.admin@example.com` became platform admin). Default now empty; explicit env provisioning only. `.env.example` updated.
- **Fixed D-02:** production `SECRET_KEY` dev-default fail-open → fail-closed guard (≥32 chars, non-default) when `APP_ENV/ENV=production`; vault key already fail-closed.
- Tracked env files contain placeholders only; local untracked `backend/.env.pilot` is gitignored (verified `git check-ignore`).
- No hardcoded passwords/API keys found in `backend/app` (grep clean). No sensitive values in app logging (grep clean).

## Platform checks
- CORS: single env-configured origin (`FRONTEND_URL`) with credentials — no wildcard.
- JWT: HS256 pinned at decode, `exp` enforced, `token_version` revocation bound.
- Uploads: `check_upload` type/size validation on document, doc-intel and portal paths; XLSX/Tally XML parsers XXE-guarded.
