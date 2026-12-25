# Architecture — TaxShield Professional

## System architecture

```
Browser (Next.js, :3000)
   │  axios clients (src/lib/api/*, shared http.ts)  JWT Bearer
   ▼
FastAPI (:8000) — app/main.py registers 14 routers (301 API route objects, 0 duplicates)
   ├── api / saas / commerce / practice / pilot   core accounting + commercial
   ├── rbac / mfa                                 identity & governance
   └── notices / compliance / tally / migration / comms / statutory / pro   Professional modules
   │  Motor (async MongoDB driver)
   ▼
MongoDB — collections + indexes created in app/database.py at startup
```

Deterministic engines only for every financial/tax/statutory computation (`analysis.py`, `rules.py` versioned registry, `gst.py`, `tds.py`, `accounting.py`, `statutory_export.py`, `pro_modules.py`). **No LLM/AI participates in any authoritative calculation.** AI-adjacent surfaces (assistant chat, document intelligence) are assistive and human-gated.

## Frontend architecture

- Next.js App Router; pages under `frontend/src/app/**` (practice desks in `app/practice/*`, client-accounting surfaces at root level, `/portal` client workspace).
- API clients in `frontend/src/lib/api/`: one shared factory/normalizer in `http.ts` (`createApiClient`, `apiHttp`, `normalize`, `extractApiError`); per-domain modules (notices, tally, migration, compliance, comms, statutory, pro) import it. The legacy monolith client remains at `src/lib/api.ts` for core accounting pages.
- Shared UI primitives in `src/components/ui/` (Card, Button, Input, Select, Badge, Table, Modal, PageLoading/EmptyState/ErrorState); layout in `components/layout/` (DashboardLayout, Sidebar with role-grouped navigation).
- The signed-in layout loads `/api/rbac/me` once and shares that role/plan context with desktop and mobile navigation. Navigation and page content fail closed while the context is unavailable; client-role users are redirected to the portal surface. These are UX controls only — **all authorization remains enforced server-side**.

## Backend architecture

- **Routers** (`backend/app/*_api.py`): HTTP surface only — auth dependencies, validation, tenant scoping, audit events; delegate to domain modules.
- **Domain modules**: `notices.py`, `compliance.py` (versioned rules registry), `tally_import.py`, `migration.py`, `comms.py` (provider abstraction), `statutory_export.py`, `pro_modules.py` (vault rules, MCA templates, advance-tax maths, extraction, portal sanitization), `rbac.py`, `commerce.py` (plans/billing/gating), `vault_crypto.py`.
- **Shared helpers**: `app/api_helpers.py` (`request_id`, `serialize`, `org_match`) consolidated from previously duplicated per-router copies.
- **Middleware**: request-context (request IDs), CORS (single configured origin), consistent error envelope `{error, code, request_id}`; validation errors → 422 envelope without stack traces.

## Database architecture

MongoDB via Motor. Every Professional collection is organization-scoped (string/ObjectId-tolerant `$in` matching) and indexed at startup. Key collections: `users`, `organizations`, `memberships`, `client_assignments`, `engagement_assignments`, `access_logs`, `subscriptions`, `billing_invoices`, `clients`, `tasks`, `doc_requests`, `notices`, `notice_activities`, `tally_jobs`, `migration_jobs`, `compliance_rules` (unique rule_code+version), `communication_logs/preferences`, `statutory_exports`, `dsc_vault`, `mca_entities/filings`, `advance_tax_schedules`, `doc_extractions`, `engagement_letters`, `portal_comments`, `portal_uploads`, `delivered_reports`, `branches` (architecture retained, UI deferred), `api_keys`, `webhooks`.

Integrity rules: migration never silently overwrites (409/skip); statutory exports immutable once generated; vault revoke destroys the stored secret in the same update; backup script (`scripts/backup.py`) covers every Professional collection (coverage enforced by test).

## API organization

| Router | Prefix | Purpose |
|---|---|---|
| api | `/api` | Auth register/login, client accounting, documents |
| saas | `/api` | Workspace, reviews, intelligence |
| commerce | `/api` | Plans, subscriptions, billing, admin console |
| practice | `/api` | Practice core (clients/tasks/engagements/workpapers/UDIN) |
| mfa | `/api/auth/mfa` | TOTP lifecycle |
| pilot | `/api` | Pilot firm/cohort/feedback |
| rbac | `/api/rbac` | Roles, members, assignments, templates, access logs |
| notices | `/api/practice/notices` | Notice tracker lifecycle + dashboard |
| compliance | `/api/practice/compliance` | Rules registry + calendar generation |
| tally | `/api/practice/tally` | Preview/confirm/export/jobs/rollback/reconcile |
| migration | `/api/practice/migration` | Bulk client import |
| comms | `/api/practice/comms` | Templates/send/consent/logs |
| statutory | `/api/practice/statutory` | Generate/history/download preparation drafts |
| pro | `/api/practice/pro` | Vault, MCA, Advance Tax, Doc Intelligence, Portal 2.0 |

The GST reconciliation endpoint calculates results from caller-supplied books and GSTR-2B records; it does not import or persist those records or runs. The current GST desk does not present fixture-backed results.

## Authentication

JWT (HS256 pinned at decode) issued at login, bound to `token_version` for logout-all/session revocation; bcrypt password hashing; login rate limiting (`AUTH_RATE_LIMIT`); TOTP MFA (`mfa.py`/`mfa_api.py`) with firm policy flag `require_mfa_for_privileged_roles` honoured on sensitive operations (e.g. vault reveal).

## RBAC

12 canonical roles (firm_owner, managing_partner, partner, manager, ca, accountant, audit_staff, gst_specialist, tax_specialist, practice_admin, client, viewer) + legacy aliases, permission templates, and per-membership custom permissions (allow-listed). Every sensitive route composes: **plan gate → permission → tenant/client ACL → domain checks**, with `ACCESS_DENIED` access-log entries on refusal. Maker–checker (SQC-1) blocks self-approval.

## Tenant isolation

`TenantContext` (org, role, branch-ready `branch_id`, assigned clients/engagements, permissions) is resolved per request from membership. Firm-wide roles see their whole org; assigned roles are client-scoped; client/viewer portal roles resolve only their linked workspace. Denials are server-side (403 + audit log), verified by suites and live black-box cross-tenant probes.

## Core services

- **Commerce/plans** (`commerce.py`): plan definitions, trial evaluation, `require_plan_feature` gating, seat/client limits, mock payment gateway, GST invoicing.
- **Audit** (`audit.py` + access logs): immutable `audit_events` and `access_logs` for sensitive actions.
- **Rules registry** (`rules.py` + `compliance.py`): versioned, provenance-labelled statutory rules with rollback.
- **Backup/restore** (`backend/scripts/`): JSONL collections + uploads mirror, SHA-256 manifest, optional HMAC seal, dry-run-first restore with same-DB overwrite refusal.

## Integrations

- **Tally:** file-based XML import/export round-trip (tested envelope documented in PRODUCT_DOCUMENTATION.md) — *not* live sync.
- **Comms:** provider abstraction with mock email/WhatsApp defaults (`DEFAULT_EMAIL_PROVIDER=mock_email`, `DEFAULT_WHATSAPP_PROVIDER=mock_whatsapp`); live providers are configuration-gated.
- **Payments:** mock gateway by default (`DEFAULT_PAYMENT_GATEWAY=mock_gateway`); card data rejected everywhere.
- **Government portals:** none. Statutory files are preparation drafts only.

## Deployment architecture

Docker Compose (dev mount mode) and `docker-compose.prod.yml` (built images, no reload). Single uvicorn worker + `next start` is the documented pilot topology; `/health` (liveness) and `/ready` (DB-backed readiness) probes included. Rollback = checkout last-good commit + rebuild; data rollback via sealed backup restore (verify first). See `SECURITY_AND_OPERATIONS.md`.
