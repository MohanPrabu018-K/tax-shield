# Development Guide — TaxShield Professional

## Setup instructions

Prerequisites: Python 3.11+, Node 18+, MongoDB reachable at `MONGODB_URL` (default `mongodb://localhost:27017`). Docker Compose is the fastest path (`docker compose up --build`); native Windows flows are scripted (`setup-windows.ps1`, `run-backend.ps1`, `run-frontend.ps1`).

```powershell
# Backend
cd backend
pip install -r requirements.txt
Copy-Item .env.example .env        # then set real secrets
python -m uvicorn app.main:app --port 8000

# Frontend (separate terminal)
cd frontend
npm install
Copy-Item .env.example .env.local
npm run dev                        # http://localhost:3000
```

Local dev defaults come from `backend/.env.example` / `frontend/.env.example`. **Never commit `.env` files** (gitignored); production refuses insecure secret defaults (see SECURITY_AND_OPERATIONS.md).

## Dependencies

- **Python** (`backend/requirements.txt`, pinned): FastAPI 0.128/Starlette 0.49.1, Motor/PyMongo, Pydantic v2 (+settings, email-validator for `EmailStr`), PyJWT (HS256; python-jose/ecdsa removed after advisory audit), bcrypt, python-multipart, PyOTP + qrcode (MFA), cryptography (vault Fernet), openpyxl/pypdf (migration + PDF text), httpx. Test-only: pytest, pytest-asyncio, mongomock-motor, synthetic fixtures. See SECURITY_AND_OPERATIONS.md for residuals (starlette 1.x-only advisories pending a compatibility pass).
- **Node** (`frontend/package.json` + lockfile): Next.js/React, axios, lucide-react, recharts, react-hot-toast, clsx + tailwind-merge. Dev: TypeScript, Tailwind/PostCSS, ESLint, Playwright. Unused packages found in cleanup (date-fns, mongodb-memory-server, faker, passlib) were removed.
- Reference datasets live in `datasets/` (tax-rule and compliance CSVs used by engines/tests) — preserve.

## Development commands

| Task | Command |
|---|---|
| Backend dev server | `cd backend && python -m uvicorn app.main:app --reload --port 8000` |
| Frontend dev server | `cd frontend && npm run dev` |
| Type-check | `cd frontend && npx tsc --noEmit` |
| Production build | `cd frontend && npm run build && npm run start` |
| Docker (dev) | `docker compose up --build` |
| Docker (prod-style) | `docker compose -f docker-compose.prod.yml up -d --build` |

## Backend testing

```powershell
cd backend
python -m pytest tests/ -q
```

- **Offline suites** (majority): mongomock-motor doubles — no services required. Covers RBAC/tenant isolation, notices, compliance, Tally round-trip, migration, comms, statutory exports, pro modules (vault/MCA/advance-tax/doc-intel/portal), personas (12), security hardening.
- **Live suites** (`test_live_*`, `test_mfa`, `test_pilot_cohort`, persona journeys): require the backend on `http://127.0.0.1:8000` with a reachable MongoDB. For admin-journey tests, provision the server explicitly, e.g. `ADMIN_EMAILS=ca.admin@example.com` (this is configuration, not a shipped default). `backend/scripts/live_test_server.py` is the historical launcher for this mode.
- Tests must never contact real clients, send real messages (mock providers), or touch production data — synthetic users only.
- For any live suite, point the backend at a dedicated test database (set `MONGODB_DB_NAME` to a test-only name before starting it); never rely on a developer or production database default.

## Frontend testing

```powershell
cd frontend
npx tsc --noEmit
npm run build
npx playwright test                  # tests/*.spec.ts — desktop + mobile projects; needs :8000 backend (webServer starts the frontend)
python ../scripts/e2e_pro_personas.py  # Python live browser E2E — needs backend :8000 + built frontend :3000
python ../scripts/audit_blackbox.py    # black-box auth/tenant probes — needs backend on AUDIT_API (default :8001) + isolated DB
```

The browser suite covers role-filtered client navigation, dashboard API error handling, and blank-by-default GST/TDS/Income Tax draft inputs in addition to the existing core flows.

## Validation appendix

Run validation against a dedicated MongoDB database; never point these commands at production data.

```powershell
# Backend regression and focused security/workflow checks
cd backend
python -m pytest tests/ -q
python -m pytest tests/test_rbac_security.py -q

# Frontend static and production checks
cd ..\frontend
npx tsc --noEmit
npm run build
npm run start -- -p 3000

# Node browser suite: run after the production server is healthy
npx playwright test

# Linked professional-desk browser harness
python ..\scripts\e2e_pro_personas.py

# Synthetic demonstration workflow verifier
cd ..\backend
python scripts/verify_demonstrations.py
```

For production-browser validation, start the backend separately with `python -m uvicorn app.main:app --port 8000`, set `MONGODB_DB_NAME` to an isolated demo/test database, wait for `/health` and `/ready`, seed synthetic data with `python scripts/seed_pitch_demo.py`, then start the already-built frontend with `npm run start -- -p 3000`. The Node suite contains the desktop/mobile auth, persona, Simulation24, GST blank-state, and linked Client Portal journeys. The Python harness validates the professional desks and portal against the same isolated stack. Use the repository's `backend/.env.example` and `frontend/.env.example` as the environment baseline; MongoDB is the only required service.

## Code conventions

- **Backend:** routers stay thin (auth → plan gate → permission → ACL → domain call → audit). Domain logic lives in non-router modules; no LLM in calculations. Shared router helpers come from `app/api_helpers.py`. Keep `pyflakes` clean (`python -m pyflakes app/`).
- **Frontend:** per-domain API modules in `src/lib/api/` import the shared client from `http.ts` — do not duplicate axios instances/interceptors. Shared UI primitives in `src/components/ui/`.
- **Determinism:** statutory/financial maths changes require authoritative evidence + fixture tests; never weaken assertions to go green.
- **Security:** every sensitive route needs backend authorization (plan + permission + client ACL) and an audit event; secrets never logged; uploaded files validated (`check_upload`).

## Folder structure

```
backend/app/        FastAPI routers (*_api.py) + domain engines + shared helpers
backend/scripts/    backup/restore, secret scan, seed/demo + verification harnesses
backend/tests/      pytest suites (offline + live)
frontend/src/app/   Next.js pages (practice desks, accounting, portal, admin, legal)
frontend/src/lib/   api clients (+http.ts shared factory), auth context, workspace
frontend/src/components/  layout + UI primitives + charts
frontend/tests/     Playwright specs
datasets/           Tax/compliance reference CSVs
scripts/            Audit + E2E harnesses
docs are consolidated into the five root Markdown files (2026 cleanup)
```

## Contribution workflow

1. Branch from `feat/taxshield-professional` (or the current integration branch); never commit to `main` directly for feature work.
2. Keep changes scoped; add/extend tests with every behaviour change (backend authorization + tests are mandatory for new features).
3. Run the full validation matrix below before requesting review.

## Git workflow

- Normal pushes only (no force-push, no history rewrite). Push the feature branch; open PRs against `main`/`release/*` as appropriate.
- Review `git diff` for secrets before committing (`.env` files are gitignored; run `backend/scripts/scan_secrets.py`).
- Meaningful commit messages (`feat:`, `fix:`, `security:`, `chore:` …).
- Before release: full pytest + tsc + build + Playwright; backup/restore rehearsal on an isolated DB.

---

## Appendix — Repository cleanup summary (2026)

Consolidated 202 Markdown files into the five canonical root documents (this file set), preserving unresolved issues/limitations in PRODUCT_DOCUMENTATION.md and SECURITY_AND_OPERATIONS.md. Removed obsolete report-generator scripts (`scripts/gen_*`, `backend/scripts/make_reports.py`), tracked generated evidence JSONs, and the tracked `frontend/tsconfig.tsbuildinfo`. Consolidated duplicated frontend API-client boilerplate into `src/lib/api/http.ts` and duplicated backend router helpers into `app/api_helpers.py`; removed unused imports (pyflakes-clean backend, tsc-verified frontend) and unused dependencies (`faker`, `passlib`, `date-fns`, `mongodb-memory-server`).

| Metric | Before | After |
|---|---:|---:|
| Tracked files | 510 | 301 |
| Folders | 104 | 97 |
| Python files | 107 | 108 (+shared helpers module) |
| TS/TSX files | 116 | 117 (+shared http client) |
| Total source LOC | 62,261 | 62,053 (61,939 at consolidation; lean pass added rate-limiting + tests) |
| Markdown files | 202 | **5** |
| Test files | 37 | 37 (none removed) |

Validation after cleanup (same commit): **212 pytest passed**, Python Playwright E2E **23/23**, `tsc --noEmit` PASS, production build PASS, black-box probes PASS. The Node Playwright specs (`frontend/tests/*.spec.ts`) show pre-existing failures that reproduce identically on the pre-cleanup baseline (`fb4a243`) — spec/app drift unrelated to this cleanup; tracked in SECURITY_AND_OPERATIONS.md limitations.

**Lean hardening pass (follow-up commit):** FastAPI 0.128/Starlette 0.49.1 pins; python-jose+ecdsa removed via PyJWT migration (HS256-only); `PyObjectId` JSON-schema hook fixed so OpenAPI generation works on Pydantic 2.14 (regression-tested); in-process rate limiting added for MFA verification, vault reveal and statutory generation. Validation: **215 pytest passed**, Python E2E 23/23, black-box 28/28, `tsc` + production build PASS. Node Playwright dev-mode specs remain flaky/pre-existing (timeouts on dev-server compile; production-build E2E green).

**Completion pass (portal/hydration/workflows):** login + MFA forms are hydration-gated like registration (no native pre-hydration submits); login now populates AuthContext before navigating (fixes dashboard bounce for SPA logins); GST desk runs persisted source reconciliation (inline API contract retained); workpaper evidence is content-checked and download-contained to the upload store; scenario update/delete shipped. Current validation: focused RBAC/GST/workpaper/scenario suite **15/15**, Python E2E **23/23**, Node Playwright **62/62** against a production build, `tsc --noEmit` PASS, and production build PASS. The full pytest run executes **219 passed and 1 failed**; the sole failure is the fixed-port live MFA test against a pre-existing `:8000` process whose in-memory MFA limiter was already exhausted. Re-run live tests with a freshly started isolated backend. Run the Node suite against a production (`npm run start`) server for reliability — the dev server's cold-compile times cause false timeouts.

**Product experience pass:** practice dashboard now renders real API data only (no fabricated KPI/urgent-item fallbacks; honest empty states); sidebar shows the signed-in user's real RBAC role/plan and filters desks by permission/entitlement (client role sees only its portal surface); mobile menu mirrors the practice navigation groups; invented display names in list fallbacks replaced with honest "Unassigned/—" and setup/client forms no longer prefill a sample firm. Pitch walkthrough (owner dashboard/clients/notices, client portal, mobile menu) verified via Playwright against `scripts/seed_pitch_demo.py` data: 12/12 checks. Validation: 215 pytest, Python E2E 23/23, `tsc` + build PASS.

**Current product-experience recheck:** full Playwright run against the production build: **56/62 passed** on desktop/mobile. The dashboard invoice quick-action test failed only in the full parallel run and passed in isolation; four client-portal assertions register users without linking them to a client workspace (the app correctly shows its no-workspace state); one mobile contractor persona timed out with the assistant response visible. Keep these failures/assertions tracked; do not weaken them or report the full browser suite as green. The separate linked-client Python portal E2E passed 23/23.
