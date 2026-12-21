# 02 — Updated Feature Inventory

Evidence: `app.main` route table (307 routes), offline + live pytest suites, `next build` route list, live Playwright E2E (23/23).

## Practice Management
| Feature | Status | Evidence |
|---|---|---|
| Practice dashboard / setup / team / workload | Implemented | pre-existing `/practice/*`, persona tests |
| Client Master + engagements + CRM | Implemented | pre-existing; bulk migration added (Phase 4) |
| Bulk client import (CSV/XLSX, templates, mapping, PAN/GSTIN/TAN validation, dup-safe) | Implemented | `migration_api`, `test_client_migration.py` |
| Tasks (12-stage) + review queue + maker-checker (SQC-1) | Implemented | `practice_api`, `saas_api/reviews` |
| Audit workpapers + UDIN | Implemented | pre-existing |
| Notice & Litigation Tracker (IT/GST/TDS/ROC/other, draft→approval→manual submission record, dashboard, activity trail) | Implemented | `notices_api`, `test_notices.py`, UI `/practice/notices` |
| Compliance Calendar (versioned rules registry w/ provenance, recurring task generation) | Implemented | `compliance_api`, `test_compliance.py`, UI `/practice/calendar` |
| Client communications (mock email/WhatsApp providers, templates, consent/opt-out, retries, logs) | Mock only (by design/config) | `comms_api`, `test_comms.py`; providers are mocks until configured |
| GST desk (8-way recon) / TDS desk / Income-tax desk | Implemented | pre-existing + statutory exports wiring |
| Statutory preparation (ITR JSON, TDS FVU-ready, GSTR-1/3B, GSTR-9/9C, Form 3CD workpapers, validation + history) | Implemented as **draft preparation** (not portal-ready, not filed) | `statutory_api`, `test_statutory_exports.py` |
| Tally XML import/export round-trip (preview, mapping, dup detection, rollback, recon) | Implemented (file exchange) | `tally_api`, `test_tally_roundtrip.py`; **not** live Tally Prime sync |
| Practice invoicing + client-business invoicing (one engine, two modes) | Implemented | `invoicing.py` consolidation |
| DSC & Credential Vault (encrypted, masked, audited reveal, expiry reminders) | Implemented | `pro_api /vault`, `vault_crypto`, `test_pro_modules.py` |
| ROC/MCA tracker (entity, directors, form checklists, SRN completion) | Implemented | `pro_api /mca` |
| Advance Tax (234C schedule, manual challans, reconciliation) | Implemented | `pro_api /advance-tax`, `pro_modules` |
| Document Intelligence (deterministic extraction draft → human confirm, corrections) | Partially implemented | Text-layer/PDF extraction + human loop implemented; OCR for scanned docs **Deferred** |
| Client Portal 2.0 (real dashboard, doc requests/uploads, compliance, fees, reports, letters, comments) | Implemented | `pro_api /portal/*`, rewritten `/portal` UI, E2E screenshot |

## Client Accounting (companion surface)
Books/ledger, transactions, banking, AIS/26AS, month-end close, financial reports (incl. Cash Flow as a report), GST/TDS computations — Implemented (pre-existing, preserved).

## Platform / SaaS
| Feature | Status |
|---|---|
| 12-role RBAC + client/engagement ACL + templates + access/audit logs + session revocation | Implemented |
| MFA (TOTP) + policy flag for privileged roles | Implemented (pre-existing) |
| SaaS billing: plans, trial, seats/client limits, upgrade/downgrade, GST invoices, mock payment gateway | Implemented (mock gateway by design for dev) |
| Plan feature gating (Starter/Professional/Enterprise) enforced server-side | Implemented |
| Backup/restore incl. new collections | Implemented (pre-existing scripts, extended index coverage) |
| Enterprise: API keys/webhooks scaffolding, white-label settings | Partially implemented (scaffolding + collections/indexes; no external consumers yet) |
| E-signature | Mock only / adapter-ready — in-app approval recorded; **no** legally valid e-signature claimed |
| WhatsApp/email delivery | Mock only until provider credentials configured |

## Deprecated / Deferred
See `03_DEPRECATED_FEATURE_REPORT.md`.
