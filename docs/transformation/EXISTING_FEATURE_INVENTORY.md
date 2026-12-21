# Phase 0 — Existing Feature Inventory

**Verification Basis:** Direct inspection of `backend/app/*.py`, `frontend/src/app/**/page.tsx`, `frontend/src/components/**`, and `backend/tests/*.py`.  
**Status Legend:**
- **Implemented**: Working frontend + backend + persistence + auth + automated tests.
- **Partially implemented**: Some layers exist, but missing backend persistence, real UI wiring, tests, or contains critical bugs/gaps.
- **Mock only**: Hardcoded UI/response data or dev-only stub without real workflow persistence.
- **Duplicated**: Multiple overlapping implementations across legacy/SMB/practice modules.
- **Missing**: Not present in codebase (or gated `False` with no implementation).

---

## 1. Core Tax Readiness & Personal Tax Engine

| Feature | Backend Files & Endpoints | Frontend Pages & Components | DB Collections | Status | Notes / Evidence |
|---|---|---|---|---|---|
| User Auth (Register, Login, JWT, Logout-All, Password Reset) | `auth.py`, `api.py` (`/api/register`, `/api/login`, `/api/me`), `commerce_api.py` (`/api/auth/password-change`, `/api/auth/password-reset/*`, `/api/auth/sessions`, `/api/auth/logout-all`) | `/login`, `/register`, `/settings` | `users`, `password_resets`, `audit_events` | **Implemented** | `token_version` revocation works; `login/page.tsx` has demo auto-register on 401. |
| TOTP MFA & Recovery Codes | `mfa.py`, `mfa_api.py` (`/api/auth/mfa/status`, `/setup`, `/enable`, `/verify`, `/disable`) | `MfaSettingsCard.tsx`, `/login`, `/practice/setup` | `users` (`mfa_*`) | **Implemented** *(reqs gap)* | `pyotp` & `qrcode` missing from `backend/requirements.txt`; card not embedded on `/settings` security tab (still shows old "2FA not shipped" text in `settings/page.tsx:314`). |
| Income Tax Deterministic Engine (Old/New Regime, 87A, Surcharge, Cess) | `analysis.py` (`compute_tax_detailed`), `rules.py` (`RuleRegistry`), `tax_periods.py`, `api.py` (`/api/tax-detail`, `/api/dashboard`, `/api/rules/*`) | `/dashboard`, `/tax`, `/reports` | `tax_rules`, `transactions`, `deductions`, `tax_payments` | **Implemented** | Verified against persona test cases (750k→39k, 930k→67080, 3.725M→889200). Zero AI in math. |
| Transactions + Bulk + CSV Import | `api.py` (`/api/transactions`, `/bulk`, `/upload-csv`), `finance.py` (`fingerprint`, `find_duplicates`) | `/transactions`, `/banking` | `transactions` | **Implemented** | Capped at 5000 rows; triggers `analysis_engine` & `auto_post_transaction`. |
| Investments, Deductions & Capital Gains | `api.py` (`/api/investments`, `/api/deductions`), `taxplus.py`, `saas_api.py` (`/api/gains/compute`, `/api/planning/opportunities`, `/api/itr/applicability`) | `/tax`, `/reports` | `investments`, `deductions` | **Implemented** | Only verified (`complete`) deductions reduce taxable income. |
| AIS / Form 26AS Reconciliation | `api.py` (`/api/ais-records`, `/api/form26as-records`, `/api/reconciliation`), `analysis.py` (`reconcile_user`) | `/ais`, `/reports` | `ais_records`, `form26as_records` | **Implemented** | Deterministic matching; mismatches create obligations. |
| Obligations, Deadlines & Readiness Score | `api.py` (`/api/obligations`, `/api/deadlines`, `/api/readiness-score`, `/api/risks`, `/api/actions`), `analysis.py` | `/dashboard`, `/obligations`, `/deadlines`, `/compliance` | `obligations`, `deadlines` | **Implemented** | Weighted score 0–100 (`0.30D + 0.25C + 0.20R + 0.15T + 0.10A`). |
| Tax Scenarios & Comparison | `api.py` (`/api/scenarios`, `/api/scenarios/compare`) | `/scenarios` (`ScenarioComparisonChart`) | `scenarios` | **Implemented** | Compares old vs new regime estimates. |
| Deterministic Multilingual Assistant & Voice | `chat.py`, `api.py` (`/api/chat/*`) | `/assistant`, `AssistantChat.tsx` | `chat_messages` | **Implemented** | EN/TA/HI + code-mix; local intent matching; browser Web Speech API wrapper. |

---

## 2. Accounting, Invoicing & Commerce Modules (Phases 3–13)

| Feature | Backend Files & Endpoints | Frontend Pages & Components | DB Collections | Status | Notes / Evidence |
|---|---|---|---|---|---|
| Double-Entry Accounting (COA, Journals, Reversal, Ledger, TB, P&L, BS, CF) | `accounting.py`, `saas_api.py` (`/api/accounts/*`, `/api/journals`, `/api/journals/{id}/reverse`, `/api/ledger/{code}`, `/api/trial-balance`, `/api/reports/*`) | `/accounting` | `accounts`, `journals` | **Implemented** | Idempotent journals (`idempotency_key`); reversal posts offsetting entry; Cash Flow included as tab. |
| Client Business Invoicing, Credit/Debit Notes, Payments | `invoicing.py`, `saas_api.py` (`/api/invoices*`, `/api/credit-notes`, `/api/debit-notes`) | `/invoices`, `/credit-notes` | `invoices`, `counters` | **Implemented** *(Duplicated with Practice Invoicing)* | GST CGST/SGST/IGST line computation, FY numbering, lifecycle transitions, auto-posts journals. |
| Parties (Customers / Vendors) & Receivables / Payables Ageing | `finance.py`, `saas_api.py` (`/api/parties*`, `/api/finance/receivables-payables`) | `/customers`, `/vendors`, `/receivables`, `/payables` | `parties`, `invoices` | **Implemented** | Ageing buckets: current, 1-30, 31-60, 61-90, 90+. |
| GST Calculator, GSTIN Checksum & Basic GSTR-1/3B Summary | `gst.py`, `saas_api.py` (`/api/gst/summary`, `/api/gst/validate`, `/api/gst/reconcile`) | `/gst` | `invoices` | **Implemented** | Preparation summary only (no GSTR JSON schema export). |
| TDS Calculator & Records | `tds.py`, `saas_api.py` (`/api/tds/sections`, `/api/tds/compute`, `/api/tds-records`, `/api/tds/summary`) | `/tds` | `tds_records` | **Implemented** | 10 common sections; 20% higher rate when PAN missing. |
| Document Upload, Download, Delete & Heuristic Classification | `api.py` (`/api/documents*`), `docsintel.py`, `saas_api.py` (`/api/docs/*`, `/api/doc-links*`, `/api/documents/{id}/verify`) | `/documents` | `documents`, `doc_links` | **Partially implemented** | Upload/download/verify works; `docsintel.py` only does filename keyword matching (no OCR/extraction). |
| Month-End Close | `intel.py` (`month_end_close`), `saas_api.py` (`/api/close/month-end`) | `/close` | `month_closes` | **Implemented** | Checks uncategorized tx, missing docs, recon issues, high-value unlinked tx. |
| Business Intelligence (Health Score, Anomalies, Cash Forecast) | `intel.py`, `saas_api.py` (`/api/intel/anomalies`, `/api/intel/forecast`, `/api/intel/health`, `/api/intel/what-changed`) | `/intelligence` | `transactions`, `documents` | **Implemented** *(To Deprecate Standalone)* | Straight-line forecast, duplicate/p90 anomaly flags, health formula. |
| Inventory & POS Billing | `inventory.py`, `saas_api.py` (`/api/products`, `/api/stock-moves`, `/api/stock/{sku}`, `/api/inventory/low-stock`, `/api/pos/bill`) | `/inventory`, `/pos` | `products`, `stock_moves`, `invoices` | **Implemented** *(To Deprecate)* | Feature-flagged (`FEATURE_INVENTORY`, `FEATURE_POS`). |
| CSV/JSON Self-Exports & Integration Status | `integrations.py`, `saas_api.py` (`/api/integrations/status`, `/api/exports/*`) | `/settings` | All user collections | **Implemented** | Honest `not_available` flags for e-Invoice/e-Waybill/WhatsApp/Email. |

---

## 3. Practice OS, Tally & Commercial SaaS Modules

| Feature | Backend Files & Endpoints | Frontend Pages & Components | DB Collections | Status | Notes / Evidence |
|---|---|---|---|---|---|
| Practice Profile & Setup Wizard | `practice.py` (`build_practice_profile`), `practice_api.py` (`/api/practice/profile`) | `/practice/setup` | `practice_profiles` | **Partially implemented (Bug)** | `POST` writes `user_id` as `str`, `GET` queries `ObjectId`, causing mismatch; wizard steps 3/5/6 have static UI lists. |
| Practice Dashboard & Attention Center | `practice.py` (`practice_attention_center`), `practice_api.py` (`/api/practice/dashboard`) | `/practice` | `clients`, `tasks`, `reviews`, `doc_requests`, `practice_invoices` | **Partially implemented** | Uses fallback hardcoded KPIs (`125` clients) if API returns null; no client/role filtering. |
| Client Master 360° & Risk Score | `practice.py` (`validate_client_record`, `compute_client_risk`), `practice_api.py` (`/api/practice/clients`, `/360`) | `/practice/clients` | `clients`, `tasks`, `doc_requests`, `engagements`, `practice_invoices` | **Partially implemented** | PAN/TAN/GSTIN validation works; no bulk import, no group consolidation endpoint, single-user `user_id` scoped. |
| CRM & Leads Pipeline | `practice.py` (`advance_lead_stage`, `convert_lead_to_client`), `practice_api.py` (`/api/practice/leads*`) | `/practice/crm` | `leads`, `clients` | **Implemented** | Kanban + convert to client; lacks audit log & RBAC. |
| Engagements & Service Catalog | `practice.py` (`DEFAULT_SERVICE_CATALOG`), `practice_api.py` (`/api/practice/services`, `/api/practice/engagements`) | `/practice/engagements` | `engagements`, `practice_services` | **Partially implemented** | Frontend hardcodes `client_id: 'clt_manual'` in create modal; no engagement-level ACLs or letter approval. |
| 12-State Tasks & Maker-Checker SQC-1 | `practice.py` (`transition_task`), `practice_api.py` (`/api/practice/tasks*`, `/workflows/generate-recurring`) | `/practice/tasks`, `/practice/reviews` | `tasks` | **Partially implemented** | State machine & unit tests exist, **but** `User` has no `role` field so `practice_api.py` defaults everyone to `"partner"`, and `is_preparer` compares `assigned_to == current_user.name` (fragile). Overlaps with legacy `/api/tasks` & `/api/reviews`. |
| Team Workload Analytics | `practice.py` (`calculate_team_workload`), `practice_api.py` (`/api/practice/team/workload`) | `/practice/team` | `practice_profiles`, `tasks` | **Partially implemented** | Reads `staff` array from `practice_profiles` (broken by `user_id` type bug) or returns 3 hardcoded defaults. |
| Audit Workpapers (SA 230) & UDIN Tracker | `practice.py` (`evaluate_audit_completeness`, `validate_udin_format`), `practice_api.py` (`/api/practice/workpapers`, `/audit/completeness`, `/udin`) | `/practice/workpapers`, `/practice/udin` | `workpapers`, `audit_checklists`, `udin_records` | **Partially implemented** | Create & list work; missing workpaper review/sign-off update endpoint, Form 3CD checklist, and file attachment linking. |
| GST Practice Desk & 8-Way Recon | `practice.py` (`reconcile_gst_8way`), `practice_api.py` (`/api/practice/gst/portfolio`, `/reconcile-8way`) | `/practice/gst` | `clients`, `tasks` | **Partially implemented** | 8-way matching logic is real & tested, **but** `/portfolio` hardcodes `recon_status: "MATCHED"` and frontend runs hardcoded demo arrays with dead WhatsApp button. |
| TDS Practice Desk & Income Tax Practice Desk | None (frontend calls `getPracticeClients` only) | `/practice/tds`, `/practice/tax` | `clients` | **Mock only (UI)** | Frontend renders hardcoded `"Q2"`, `"100% Verified"`, `"72% Clients"`, `"100% Matched"`, `"100% READY"`. |
| Practice Compliance Calendar | None (no backend endpoint) | `/practice/calendar` | None | **Mock only (UI)** | Static `STATUTORY_EVENTS` array in React component; prev/next month buttons do nothing. |
| Practice Fee Billing & Ageing | `practice.py` (`calculate_fee_ageing`), `practice_api.py` (`/api/practice/finance/*`) | `/practice/finance` | `practice_invoices`, `practice_receipts` | **Partially implemented** *(Duplicated)* | Works for basic issue/receipt/ageing, **but** separate engine from `invoicing.py`; UI falls back to mock ₹4,50,000 if empty; `practice_attention_center` has a bug checking `"60_plus"` key. |
| Client Portal | `practice_api.py` (`/api/portal/dashboard`) | `/portal` | `clients`, `doc_requests`, `practice_invoices` | **Partially implemented / Mock UI** | Backend looks up by `email` (no role/ACL guard) and returns hardcoded compliance summary; frontend renders static mock doc requests, reports, and fake message toast. |
| Tally XML Import / Export | `tally_import.py`, `practice_api.py` (`/api/practice/migration/tally/preview`, `/import`) | None (no UI page!) | `journals` | **Partially implemented** | Unit tests pass for `tally_import.py`, **but** no frontend UI, no export endpoint, `import` writes `"entries"` instead of `"lines"`, and ledgers are discarded. |
| SaaS Billing, Plans & Entitlements | `commerce.py`, `commerce_api.py` (`/api/billing/*`) | `/pricing`, `/billing` | `subscriptions` | **Partially implemented** | `free/starter/business/pro/ca` plans exist with `manual`/`test` adapters; `require_feature()` never enforced; no GST invoice generation for TaxShield subscription fees. |
| Support, Notifications, Consent, Account Deletion, Admin, Pilot | `commerce_api.py` (`/api/support*`, `/api/notifications*`, `/api/consents`, `/api/account/deletion/*`, `/api/admin/*`), `pilot_api.py` (`/api/pilot/register`, `/api/admin/pilot/*`, `/api/feedback`) | `/support`, `/notifications`, `/settings`, `/admin`, `/pilot/register`, legal pages | `support_tickets`, `notifications`, `consents`, `incidents`, `pilot_firms`, `user_feedback` | **Implemented** *(with gaps)* | Email is devlog-only; admin gated by `ADMIN_EMAILS` / `is_admin`; `pilot_api.py` doc_requests query uses `practice_id` which doesn't match `saas_api.py` `user_id`. |

---

## 4. Missing Target Capabilities (Phase 2–12 Gap Summary)
1. **Notice & Litigation Management** (Phase 2) — **Missing**
2. **Tally Round-Trip Export, Ledger Sync, Journal Mapping & UI** (Phase 3) — **Missing / Broken**
3. **Bulk Excel/CSV Client Onboarding & Migration** (Phase 4) — **Missing**
4. **Real 12-Role RBAC + Client/Engagement ACLs + Access/Session Logs + Encryption** (Phase 5) — **Missing**
5. **Versioned Rules-Driven Compliance Calendar & Task Evidence Engine** (Phase 6) — **Missing**
6. **Client Communication Architecture (Email/WhatsApp Templates, Consent, Retries, Opt-Out, Mock Providers)** (Phase 7) — **Missing**
7. **Statutory File Preparation & Schema-Validated Exports (ITR JSON, FVU-ready TDS, GSTR JSON, GSTR-9/9C, Form 3CD)** (Phase 8) — **Missing**
8. **Advanced Modules: DSC & Credential Vault, ROC/MCA Tracker, Advance Tax Desk, Document Intelligence Extraction/Review** (Phase 9) — **Missing**
9. **Client Portal 2.0 Real End-to-End Integration (Doc requests, uploads, invoices, reports, engagement approval, comments)** (Phase 10) — **Mock UI / Partial**
10. **TaxShield SaaS Billing GST Invoices & Upgrade/Downgrade + STARTER/PROFESSIONAL/ENTERPRISE Feature Gating** (Phases 11–12) — **Partial / Missing**
