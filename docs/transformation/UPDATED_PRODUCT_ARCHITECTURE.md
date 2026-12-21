# Phase 0 — Updated Product Architecture (`TaxShield Professional`)

**Design Principles:**
1. **Incremental Evolution, Zero Rewrite:** Preserve the FastAPI + Motor (MongoDB 7) + Next.js 15 App Router monolith and all existing working routes/collections.
2. **Deterministic Statutory Kernel:** All tax, GST, TDS, accounting, and compliance due-date calculations remain 100% deterministic, rule-based, and versioned. Zero AI in statutory math.
3. **Tally Companion Architecture:** TaxShield Professional complements Tally Prime via validated XML round-trip exchange, chart-of-accounts mapping, reconciliation, compliance workflows, and SA 230 audit documentation.
4. **Strict Domain & Tenant Isolation:**
   - **Multi-Tenant Firm Boundary (`organization_id`)**: Every practice resource belongs to a firm (`organization_id`), with optional `branch_id` (hidden UI, active backend schema).
   - **Practice vs Client Book Boundary**: Firm fee billing (`mode="practice_fee"`) is completely isolated from client accounting books (`mode="client_business"`).
   - **Client & Engagement ACLs**: Staff only access assigned clients/engagements unless holding firm-wide partner/owner/admin authority; Client/Viewer users only see their own client entity's sanitized portal data.
5. **Backend-Enforced RBAC & Plan Gating:** Every sensitive route enforces `Depends(require_permission(...))` and `Depends(require_plan_feature(...))`.

---

## 1. High-Level System Architecture

```text
+-----------------------------------------------------------------------------------+
|                        NEXT.JS 15 APP ROUTER (FRONTEND)                           |
|  - Role-Scoped Navigation & Dashboards (12 Roles)                                 |
|  - Practice OS (/practice/*): Dashboard, Clients 360, Bulk Import, Tally Companion|
|    Notices & Litigation, Tasks (12-State), Maker-Checker Reviews, Compliance Cal, |
|    GST 8-Way Desk, TDS/FVU Desk, Income Tax/ITR Desk, SA 230 Workpapers & 3CD,    |
|    UDIN, DSC Vault, ROC/MCA, Advance Tax, Doc Intelligence, Practice Finance      |
|  - Client Portal (/portal/*): Doc Requests, Uploads, Status, Invoices, Approvals  |
|  - Admin & SaaS Billing (/billing, /pricing, /admin, /settings)                   |
|  - Deprecated Standalone Routes Hidden (/pos, /inventory, /intelligence)          |
+-----------------------------------------+-----------------------------------------+
                                          | HTTPS / REST JSON + Bearer JWT (+ TOTP MFA)
                                          v
+-----------------------------------------------------------------------------------+
|                         FASTAPI BACKEND (/api/*)                                  |
|  Middleware: RequestContextMiddleware (X-Request-ID, Security Headers, Errors)    |
|  Guards: get_current_active_user -> TenantContext (org, role, branch, client_acl) |
|          -> require_permission(perm) -> require_plan_feature(feature)             |
+-----------------------------------------+-----------------------------------------+
                                          |
        +---------------------------------+---------------------------------+
        |                                 |                                 |
        v                                 v                                 v
+-------------------+         +-----------------------+         +-------------------+
| PRACTICE & OPS    |         | DETERMINISTIC ENGINES |         | INFRA & ADAPTERS  |
| - rbac.py         |         | - analysis.py (IT)    |         | - audit.py        |
| - practice.py     |         | - rules.py (Registry) |         | - vault_crypto.py |
| - notices.py      |         | - accounting.py       |         | - comms.py (Mock) |
| - onboarding.py   |         | - invoicing.py (2-mod)|         | - billing.py(Mock)|
| - compliance.py   |         | - gst.py / tds.py     |         | - docsintel.py    |
| - mca.py          |         | - statutory_export.py |         | - backup.py       |
| - advance_tax.py  |         | - tally_import.py     |         | - webhooks.py     |
+-------------------+         +-----------------------+         +-------------------+
                                          |
                                          v
+-----------------------------------------------------------------------------------+
|                            MONGODB 7 (PERSISTENCE)                                |
|  Tenant & Security: organizations, branches, users, memberships,                  |
|    client_assignments, engagement_assignments, access_logs, audit_events, dsc_vault|
|  Practice Core: practice_profiles, clients, leads, engagements, engagement_letters|
|    tasks, reviews, notices, notice_activities, compliance_rules, communication_logs|
|  Accounting & Tax: accounts, journals, parties, invoices, counters, transactions, |
|    investments, deductions, tax_payments, ais_records, form26as_records,            |
|    tds_records, statutory_exports, advance_tax_schedules, tally_jobs, migration_jobs|
|  Audit & Docs: workpapers, audit_checklists, udin_records, documents,             |
|    doc_requests, doc_links, doc_extractions, mca_entities, mca_filings            |
|  SaaS & Portal: subscriptions, billing_invoices, notifications, support_tickets,  |
|    consents, portal_comments, api_keys, webhooks, tax_rules                       |
+-----------------------------------------------------------------------------------+
```

---

## 2. Router Modularization Plan

To prevent monolithic router bloat and enable parallel team ownership:

| Router Module | Prefix | Responsibility |
|---|---|---|
| `api.py` (existing) | `/api` | Core personal tax, transactions, documents, obligations, deadlines, scenarios, AIS/26AS, chat |
| `saas_api.py` (existing) | `/api` | Accounting (COA/journals/reports), unified client-mode invoicing, parties, GST/TDS summaries, legacy compat |
| `commerce_api.py` (existing) | `/api` | Auth extras, sessions, SaaS billing/subscriptions/GST billing invoices, consents, deletion, support, admin |
| `mfa_api.py` (existing) | `/api/auth/mfa` | TOTP MFA setup, enable, verify, disable |
| `pilot_api.py` (existing) | `/api` | Pilot registration, cohort admin, workflow feedback |
| `practice_api.py` (existing, refactored) | `/api/practice`, `/api/portal` | Practice profile, dashboard, Client Master 360, CRM, engagements, 12-state tasks, reviews, workpapers, UDIN, GST/TDS/Tax desks, practice finance |
| `rbac_api.py` (new) | `/api/rbac` | Organization/firm team members, 12-role assignments, permission templates, client/engagement ACLs, access logs, branch-ready settings, white-label/API keys/webhooks |
| `notices_api.py` (new) | `/api/practice/notices` | Notice & Litigation Tracker, draft replies, reviewer approval, hearing calendar, notice dashboard |
| `tally_api.py` (new) | `/api/practice/tally` | Tally Prime XML import preview, ledger/voucher mapping, confirm import, XML export, job history, rollback, reconciliation |
| `migration_api.py` (new) | `/api/practice/migration` | Bulk Excel/CSV client onboarding templates, field mapping, PAN/GSTIN/TAN validation, duplicate detection, migration history |
| `compliance_api.py` (new) | `/api/practice/compliance` | Versioned compliance rules registry, configurable compliance calendar, recurring task generation, evidence & reminders |
| `comms_api.py` (new) | `/api/practice/comms` | Notification templates, mock Email/WhatsApp dispatchers, consent & opt-out management, delivery logs & retries |
| `statutory_api.py` (new) | `/api/practice/statutory` | ITR JSON, TDS FVU-ready, GSTR-1/3B/9/9C JSON/reports, Form 3CD working papers, pre-export validation, export history |
| `advanced_api.py` (new) | `/api/practice/vault`, `/api/practice/mca`, `/api/practice/advance-tax`, `/api/practice/docs-intel` | DSC & Credential Vault, ROC/MCA Compliance Tracker, Advance Tax Management, Document Intelligence extraction & human review |

---

## 3. Data & Security Boundaries

1. **Multi-User Firm Tenancy Migration Strategy:**
   - Existing single-user accounts auto-bootstrap a default `Organization` (`firm_id = org._id`) and an `owner` (`firm_owner`) `Membership` seamlessly on first authenticated request or migration helper, preserving `user_id` compatibility on legacy documents while attaching `firm_id` and `client_id` to all new/migrated practice records.
2. **Invoicing Engine Consolidation (`invoicing.py`):**
   - `mode = "client_business"`: writes to `db.invoices` (scoped to `firm_id` + optional `client_id`), posts to client COA (`1100 AR`, `4000 Sales`, `2100 GST Output`).
   - `mode = "practice_fee"`: writes to `db.practice_invoices` (or `db.invoices` with `mode="practice_fee"` + adapter view for `/api/practice/finance/invoices`), uses firm SAC `9982`, never posts to client COA.
3. **Zero-Cost & Honest Adapter Boundary:**
   - Email, WhatsApp, Payment Gateway, and E-Signature use clean interface abstractions with deterministic **Mock/Dev providers** in development and tests, clearly labelled as non-live adapters.
