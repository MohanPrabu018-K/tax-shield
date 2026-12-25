# TaxShield Professional — CA Practice SaaS

TaxShield Professional is a **Tally companion** (not a Tally replacement) and an operating platform for Indian Chartered Accountant firms, individual CAs, tax consultants, GST/TDS practitioners, audit firms, accountants and their clients. It centralises client management, compliance, accounting review, taxation, audit workflows, document/approval collection, notices, communication and professional-fee billing in one multi-tenant workspace.

**It does not file with any government portal, does not synchronise live with Tally Prime, and makes no legally-valid e-signature claim** (see *Important limitations*).

## Main capabilities

- **Practice core:** client master (360°), engagements, tasks (12-stage), team workload, review queue with maker–checker (SQC-1), audit workpapers (SA 230), UDIN tracker.
- **Compliance desks:** GST, TDS, Income Tax, versioned compliance calendar generating recurring tasks from a reviewable rules registry. Statutory drafts require practitioner-entered client data; forms do not seed sample values.
- **Notice & Litigation Tracker:** IT/GST/TDS/ROC/other notices, deadlines, hearings, draft replies with reviewer approval, manual submission recording (never auto-submitted), dashboard + activity/audit trails.
- **Tally companion:** XML import/export round-trip with preview, ledger/voucher-type mapping, duplicate detection, validation reports, rollback and trial-balance reconciliation.
- **Client migration:** bulk CSV/XLSX onboarding with templates, field mapping, PAN/GSTIN/TAN validation, duplicate-safe import (never silent overwrite), XXE-guarded parsers.
- **Statutory preparation:** schema-validated *draft* preparation — ITR JSON, TDS FVU-ready, GSTR-1/3B, GSTR-9/9C, Form 3CD workpapers — with pre-export validation, source references and generation history. Files are labelled `VALIDATED_DRAFT_ONLY`, never "portal-ready".
- **Professional modules:** encrypted DSC & Credential Vault (masked, audited reveal, expiry reminders), ROC/MCA tracker, Advance Tax (234C schedules + manual challan reconciliation), Document Intelligence (deterministic extraction → human confirmation; OCR for scans deferred).
- **Client Portal:** real, sanitized, client-scoped workspace — document requests/uploads, live compliance status, fee invoices, delivered reports, engagement-letter in-app approvals, comments, communication history.
- **Communication:** provider-abstracted email/WhatsApp reminders with templates, consent/opt-out, retries and delivery logs — **mock providers by default**; live delivery requires provider configuration.
- **SaaS billing:** Starter/Professional/Enterprise plans, trials, seat/client limits, upgrade/downgrade, TaxShield GST invoices, mock payment gateway (live gateway is a separate configured integration; card data is never accepted or stored).

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | Next.js (App Router, TypeScript), Tailwind CSS, axios, lucide-react |
| Backend | FastAPI, Motor/PyMongo, Pydantic v2, bcrypt, PyJWT (HS256), cryptography (Fernet vault) |
| Database | MongoDB (indexes created at startup in `backend/app/database.py`) |
| Tests | pytest (+ mongomock-motor offline doubles), Playwright (Node + Python harnesses) |

## Repository structure

```
backend/            FastAPI app (app/*_api.py routers, domain engines), scripts (backup/restore/verify), tests
frontend/           Next.js app (src/app pages, src/lib/api clients), Playwright specs in tests/
datasets/           Reference tax-rule/compliance CSV datasets used by engines/tests
scripts/            Audit/E2E harnesses (audit_blackbox.py, e2e_pro_personas.py)
docker-compose.yml / docker-compose.prod.yml
README.md  ARCHITECTURE.md  PRODUCT_DOCUMENTATION.md  DEVELOPMENT_GUIDE.md  SECURITY_AND_OPERATIONS.md
```

## Quick start

### Docker (recommended)

```bash
docker compose up --build
# Frontend: http://localhost:3000   Backend: http://localhost:8000   (API docs at /docs)
```

### Manual (native Windows friendly)

```powershell
# Backend (new terminal)
cd backend
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000

# Frontend (new terminal)
cd frontend
npm install
npm run dev        # or: npm run build && npm run start
```

Requires a reachable MongoDB (`MONGODB_URL`, default `mongodb://localhost:27017`) — see `run-backend.ps1` / `setup-windows.ps1` at repo root for the scripted local setup.

## Environment setup

Copy the examples and supply real secrets — **never use defaults with live data**:

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

Key variables: `SECRET_KEY` (≥32 random chars; production start-up refuses insecure defaults), `VAULT_ENCRYPTION_KEY` (required in production), `ADMIN_EMAILS` (explicit platform-admin list; empty = no email-based admins), `MONGODB_URL`, `MONGODB_DB_NAME`, `FRONTEND_URL`, `BACKUP_SEAL_SECRET`. Full list: `SECURITY_AND_OPERATIONS.md`.

## Pitch demo (isolated, synthetic)

```bash
# backend running against a DEMO database only — never production
python scripts/seed_pitch_demo.py
```

Creates a firm-owner account (`demo.owner@taxshield.demo` / `DemoPitch2026!`), three clients, compliance tasks, an invoice, a notice, portal requests/reports and a linked client user (`demo.client@apex.demo` / `DemoClient2026!`). See `PRODUCT_DOCUMENTATION.md` → *Demo accounts & seeded pitch data*.

## Testing

```powershell
cd backend
python -m pytest tests/ -q                      # offline suites use mongomock; live suites need :8000 up
cd ../frontend
npx tsc --noEmit
npm run build
npx playwright test                            # Node Playwright specs (desktop + mobile)
python ../scripts/e2e_pro_personas.py          # Python live browser E2E (needs :8000 + :3000)
```

See `DEVELOPMENT_GUIDE.md` for the full matrix.

## Important limitations

- **No government filing** — statutory outputs are preparation drafts to verify in official utilities.
- **No live Tally sync** — file-based XML exchange only.
- **Mock delivery/payments by default** — email/WhatsApp/payment providers and e-signature are configuration-gated integrations, not live until configured and tested.
- **Document Intelligence is partial** — no OCR for scanned PDFs (explicit error instead of fabricated values); extractions are never authoritative until human-confirmed.
- **Branch UI deferred** — multi-branch architecture (`branch_id`, Enterprise feature) exists; admin UI is not in this release.
- **GST reconciliation UI deferred** — the calculation endpoint accepts supplied records, but the GST desk does not import/link books and GSTR-2B source records or persist reconciliation runs. The desk does not show synthetic reconciliation results.
- **Workpaper evidence attachments deferred** — the workpaper desk can create and list workpapers, but cannot attach supporting documents.
- POS and standalone Inventory are **deprecated** (pages remain with banners; historical data preserved, navigation removed).

Further detail: `PRODUCT_DOCUMENTATION.md` (features/status), `ARCHITECTURE.md` (system design), `SECURITY_AND_OPERATIONS.md` (security + operations).
