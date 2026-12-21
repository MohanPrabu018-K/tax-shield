# 04 — New Feature Implementation Reports (Phases 2–13)

Status key: **Implemented** = frontend + backend + persistence + authorization + validation + tests working. **Partially implemented**, **Mock only**, **Deferred**, **Blocked** used honestly.

## Phase 2 — Notice & Litigation Tracker · Implemented
IT/GST/TDS/ROC/Other notices with reference no., authority, client, issue/receipt dates, reply deadlines, hearings, assignee, documents, comments, draft replies, reviewer approval (maker-checker, no self-approval), manual-only submission recording, reminders hook, activity + audit trails. Dashboard buckets: new / upcoming deadlines / overdue / hearings / pending reviews / closed. UI: `/practice/notices`. Tests: `test_notices.py`.

## Phase 3 — Tally Round-Trip · Implemented (file exchange)
XML import (masters+vouchers), ledger/voucher-type mapping, duplicate detection, validation + error reports, export of masters/vouchers, re-import verification, reconciliation (trial balance), job history, rollback, preview/confirm. Malformed XML, XXE, missing ledgers, duplicate vouchers, invalid dates, unbalanced amounts tested. **Not** claimed as live Tally Prime synchronization. Tests: `test_tally_roundtrip.py`, `test_tally_import.py`. UI: `/practice/tally`.

## Phase 4 — Client Onboarding & Migration · Implemented
CSV/XLSX bulk import, downloadable templates, field mapping, PAN/GSTIN/TAN validation, duplicate detection (409 / skip-duplicates, never silent overwrite), preview + confirmation + history, XLSX XXE pre-scan. Tests: `test_client_migration.py`. UI: `/practice/clients` import flow.

## Phase 5 — RBAC & Security · Implemented
12 canonical roles (+legacy aliases), permission templates, client/engagement ACLs, branch-ready context, restricted docs/finance permissions, session revocation (token_version), access + audit logs, Fernet vault crypto, MFA policy hook. Cross-tenant, cross-client, privilege escalation, unauthorized doc, session expiry tested (`test_rbac_security.py`, `test_personas_pro.py`). MFA (TOTP) pre-existing and wired; recommended-for-privileged-roles metadata surfaced.

## Phase 6 — Compliance Automation · Implemented
Versioned rules registry (rule_code+version unique, provenance, effective dating) generating recurring tasks from client registrations/services/entity/FY/period across GST, TDS, ITR, Advance Tax, ROC/MCA, Tax Audit. Tasks carry assignee/reviewer/status/documents/evidence/reminder history. No hardcoded “current” deadlines presented as truth — rules carry provenance and are reviewable. Tests: `test_compliance.py`. UI: `/practice/calendar`.

## Phase 7 — Client Communication · Mock only (providers), Implemented (architecture)
Provider abstraction with mock email/WhatsApp providers, templates for all reminder categories, consent/opt-out enforcement, deterministic failure + retry, delivery logs, notice-reminder dispatch. No real messages sent in tests; live delivery requires provider configuration (documented, not faked). Tests: `test_comms.py`. UI: `/practice/communications`.

## Phase 8 — Statutory File Preparation · Implemented as draft preparation
ITR JSON, TDS FVU-ready, GSTR-1/3B JSON, GSTR-9/9C, Form 3CD workpapers. Every file: schema validation before download, validation errors surfaced, source-data references, generation history, FY/period preserved. Status label is `VALIDATED_DRAFT_ONLY` — never “portal-ready”, never auto-filed. Domain permissions enforced (GST desk ≠ tax desk). Tests: `test_statutory_exports.py`. UI: `/practice/statutory`, `/practice/gst|tds|tax`.

## Phase 9.1 — DSC & Credential Vault · Implemented
Fernet (AES+HMAC) encryption at rest, masked listing, audited one-time reveal (vault:unlock + MFA-if-policy), expiry buckets + 30/90-day reminders, revoke destroys stored secret. Raw private-key/PKCS#12 material rejected at write. DSC keys remain token-held. Tests: `test_pro_modules.py` (vault), `test_rbac_security.py` (crypto).

## Phase 9.2 — ROC/MCA Tracker · Implemented
Company profile (CIN validation, directors with DIN validation), form filings (AOC-4, MGT-7, MGT-7A, ADT-1, DIR-3-KYC) with provenance-labelled checklists, completion gated on checklist + SRN. Due dates entered per client (not fabricated). Tests: `test_pro_modules.py`.

## Phase 9.3 — Advance Tax · Implemented
234C cumulative instalment schedules (standard 15/45/75/100; presumptive single), manual Challan-280 records (BSR/serial/date/amount validation), cumulative reconciliation. 234B/234C interest is **flagged for filing computation**, not authoritatively computed; challan bank-verification explicitly not claimed. Tests: `test_pro_modules.py`.

## Phase 9.4 — Document Intelligence · Partially implemented
Deterministic (regex) extraction from text layers/PDFs for Form 16, bank statements, invoices, tax docs: preview → human confirmation → correction history + audit. `authoritative=False` until confirmed. Scanned-PDF OCR: **Deferred** (explicit error, never faked). Tests: `test_pro_modules.py`.

## Phase 10 — Client Portal Enhancement · Implemented
Real API-backed portal: pending doc requests with secure byte uploads, live compliance tasks, open fee invoices (whitelisted fields), delivered reports, engagement letters with in-app approval (adapter-ready e-sign, explicitly not a legal signature), comments, communication history. Internal fields stripped (`sanitize_client_view`). Strict per-client isolation tested. UI: `/portal` rewritten (no hardcoded filings).

## Phase 11 — SaaS Billing · Implemented (mock gateway)
Plans, 14-day trial evaluation, seat/client limits, subscription status/renewals, upgrade/downgrade, TaxShield GST invoices, payment history, mock payment gateway abstraction. Card fields rejected everywhere. Live gateway: separate configured integration (not claimed). Tests: `test_m1_packaging_billing.py`, `test_live_commercial.py`.

## Phase 12 — Packaging · Implemented
STARTER / PROFESSIONAL / ENTERPRISE feature sets in `commerce.py`; every Professional route gated server-side via `require_plan_feature`. Legacy plan aliases honoured.

## Phase 13 — UX · Implemented (incremental)
Role-grouped sidebar (incl. new Professional Desks), client-centric portal, consistent cards/tables/forms, empty/error states, confirmations for destructive/sensitive actions (vault revoke/reveal, filing completion), responsive layouts. No speculative widgets added.
