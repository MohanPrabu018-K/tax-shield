# Product Documentation — TaxShield Professional

## Product overview

TaxShield Professional is a practice-operating SaaS for Chartered Accountant firms and their clients: serve clients efficiently, manage compliance and deadlines, handle accounting/taxation/audit workflows, collect documents and approvals, track and collect professional fees, and maintain security/accountability/audit trails. It is a **Tally companion** (interoperability, reconciliation, review) — not a Tally replacement — and a **preparation** tool for statutory filings, never a filing channel.

## Target users

CA firms (solo to multi-partner), tax/GST consultants, audit firms, accounting/bookkeeping agencies, and their business/individual clients via the Client Portal.

## User roles (12 canonical)

Firm Owner · Managing Partner · Partner · Manager · CA · Accountant · Audit Staff · GST Specialist · Tax Specialist · Practice Administrator · Client · Viewer — with permission templates, client/engagement assignments, and firm-wide vs assigned-client scoping (see ARCHITECTURE.md → RBAC).

## Packaging (enforced server-side)

| Plan | Highlights |
|---|---|
| **STARTER** | Client Management, Practice Dashboard, Tasks, Compliance Calendar, Documents, basic GST/TDS, Tally Import |
| **PROFESSIONAL** | + Notice Tracker, Income Tax desk, Audit Workpapers, Maker–Checker, advanced GST reconciliation, Client Portal, Notifications, Tally Import/Export, Practice Finance, bulk migration, statutory exports, advance tax, document intelligence |
| **ENTERPRISE** | + advanced permissions, multi-branch architecture, white-label settings, public API keys/webhooks scaffolding, advanced reporting, enterprise security controls, DSC Vault, MCA tracker |

Feature gating is enforced on the backend (`require_plan_feature`) — never frontend-only. Paid-plan details, trials, seat/client limits and upgrade/downgrade live in SaaS Billing (mock payment gateway in development configuration).

## Complete feature inventory (status key)

**Implemented** = frontend + backend + persistence + authorization + validation + tests working · **Partially implemented** · **Mock only** = integration surface exists, external provider not live · **Deferred** · **Deprecated** = data preserved, surface retired.

### Practice management
- Practice dashboard/setup/team workload, client master 360°, engagements, CRM/leads — **Implemented**
- Tasks (12-stage), review queue, maker–checker approval, UDIN — **Implemented**; audit workpapers support create/list plus evidence attachments (content-checked uploads, contained downloads), submit-for-review and independent approve/revision-request review with maker–checker enforced server-side — **Implemented**
- Bulk client onboarding/migration (CSV/XLSX, templates, mapping, PAN/GSTIN/TAN validation, duplicate-safe) — **Implemented**

#### Workpapers and evidence

Workpapers accept PDF, PNG, JPEG, TXT, and CSV evidence attachments. Uploads are size/type/signature validated, stored under the configured uploads directory, and returned without exposing the server path. A preparer submits a workpaper for review; an independent reviewer can approve it or request revisions, with the decision, reviewer, notes, and timestamps retained in review history. The server rejects self-review and rechecks tenant/client access on both metadata and download routes.

### Compliance desks
- GST desk — **Implemented** including user-imported source records (purchase register + GSTR-2B CSV/JSON with validation), persisted reconciliation runs/history, and GSTIN-mismatch reporting; sources are honestly labelled user imports (TaxShield never fetches from GSTN). The original inline-records reconciliation API remains supported for compatibility.
- TDS and Income Tax desks — **Implemented** for practitioner-entered statutory preparation workflows.
- Compliance Calendar from versioned rules registry (GST/TDS/ITR/Advance Tax/ROC/Tax Audit) with provenance — **Implemented**
- Notice & Litigation Tracker (all notice types, draft→approval→manual submission record, hearings, dashboard) — **Implemented**

#### GST source reconciliation

The GST desk imports books and portal 2B extracts from CSV or JSON after validating the source shape and client scope. Each source is owned by its firm/client context. Reconciliation is deterministic and reports matched records, missing records, value mismatches, GSTIN mismatches, duplicates, and ITC review items. Runs are persisted and exposed through reconciliation history, while the legacy inline `books_records` / `portal_2b_records` request contract remains available for existing integrations. TaxShield does not claim GSTN connectivity or fabricate portal data.

### Accounting companion
- Books/ledger, transactions, banking/reconciliation, AIS/Form 26AS, month-end close, financial reports (incl. Cash Flow *as a report*) — **Implemented**
- Tally XML round-trip (import/export, mapping, duplicate detection, rollback, reconciliation) — **Implemented (file exchange only)**
- Journal reversal inside Accounting; anomalies as contextual warnings in reconciliation/audit — **Implemented/Consolidated**

### Professional modules
- DSC & Credential Vault (encrypted, masked, audited reveal, expiry reminders) — **Implemented** (Enterprise)
- ROC/MCA Tracker (AOC-4/MGT-7/7A/ADT-1/DIR-3-KYC checklists, SRN completion) — **Implemented** (Enterprise)
- Advance Tax (234C schedules, manual Challan-280 records, reconciliation; interest flagged, not computed) — **Implemented**
- Document Intelligence (Form 16/bank/invoice extraction → human confirmation, correction history) — **Partially implemented** (no OCR for scanned docs — explicit error, never fabricated)
- Statutory preparation: ITR JSON, TDS FVU-ready, GSTR-1/3B, GSTR-9/9C, Form 3CD workpapers (validated drafts + history) — **Implemented as preparation** (never portal-ready, never filed)

### Client Portal
Secure document requests/uploads, live compliance status, fee-invoice visibility, delivered reports, engagement-letter in-app approvals, comments, communication history — strict per-client isolation, internal fields stripped — **Implemented**. E-signature: **Mock only / adapter-ready** (in-app approval recorded; explicitly not a legal signature).

### Scenarios

Users can create, update, and delete their own tax scenarios. Update/delete operations require the authenticated owner, active non-viewer permissions, and the current organization scope; cross-tenant or non-owner access returns not-found rather than revealing the record. Mutations write `SCENARIO_UPDATED` / `SCENARIO_DELETED` audit events. Scenario comparison remains a calculation over stored scenario values and does not imply a filing or tax authority result.

### Communication & billing
- Email/WhatsApp notification architecture (templates, consent/opt-out, retries, logs) — **Implemented architecture; Mock only providers** until configured
- SaaS billing (plans, trials, limits, GST invoices, payment history) — **Implemented** with **Mock only** payment gateway in dev configuration

### Deprecated / deferred
POS (standalone) — **Deprecated** · Inventory (standalone) — **Deprecated** (values may surface as audit info) · Business Health Score & Forecasting as standalone modules — **Deferred** (engines retained internally) · Branch management UI — **Deferred** (architecture + Enterprise entitlement retained) · Enterprise API keys/webhooks — **Partially implemented** (scaffolding)

## Professional desks (UI)

`/practice` overview · clients · engagements · tasks · team · reviews · workpapers · gst · tds · tax · udin · calendar · notices · tally · communications · statutory · vault · mca · advance-tax · doc-intel · finance · billing

## Client Portal

`/portal` — clients see only their own workspace: pending document requests with secure uploads, compliance tasks (upcoming/overdue), open professional-fee invoices, delivered reports, engagement letters awaiting approval, and message/comment threads. Firm staff can preview a client workspace under the same ACL rules.

## Demo accounts & seeded pitch data

For presentations, seed an **isolated demo database** (never production) with:

```bash
python scripts/seed_pitch_demo.py   # backend on :8000, DEMO database only
```

This creates a coherent synthetic workspace: firm-owner account, three clients (company/LLP/individual), compliance tasks (incl. one overdue GSTR-3B), a practice-fee invoice, a GST notice, a portal document request, a delivered report, an engagement letter awaiting approval, and a linked client-portal user.

| Demo account | Email | Password | Role |
|---|---|---|---|
| Firm owner | `demo.owner@taxshield.demo` | `DemoPitch2026!` | Firm Owner (real RBAC context in sidebar) |
| Client user | `demo.client@apex.demo` | `DemoClient2026!` | Client (sees only Apex Precision workspace) |

The practice dashboard and Attention Center render **real API data only** — empty workspaces show zeros and honest empty states; dashboard API failures render an error state rather than zero-valued data. Draft forms start blank instead of attaching canned values to a selected client. Sidebar, mobile navigation, and protected page content use the signed-in user's RBAC permissions and plan entitlements (`/api/rbac/me`); client-role users see only their portal surface.

## Known limitations (unresolved, preserved honestly)

1. No government-portal filing or challan verification; statutory outputs require official-utility validation.
2. No live Tally Prime sync; no live email/WhatsApp/payment/e-sign until providers are configured and tested in staging.
3. Document Intelligence has no OCR; scanned documents error explicitly.
4. Branch administration UI deferred.
5. Role-desk pages share the underlying practice APIs; role-specific dashboard composition is incremental.
6. GST reconciliation operates only on user-imported records (books + GSTR-2B extracts); there is no GSTN connectivity and no synthetic reconciliation output is ever presented.
7. Scenario update/delete and workpaper evidence/review are implemented (see feature inventory); scenario *comparison* remains computed from stored scenario values only.
