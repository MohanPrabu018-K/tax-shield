# 05 — Updated API Documentation

Base: `/api` (FastAPI; OpenAPI at `/docs` when running). Auth: `Authorization: Bearer <JWT>` on all practice routes. Errors: `{error, code, request_id}` envelope; 401/403/404/409/422 semantics preserved.

## Router map (all registered in `backend/app/main.py`)
| Router | Prefix | Purpose |
|---|---|---|
| api | `/api` | Client accounting, documents, auth register/login |
| saas | `/api` | SaaS workspace, reviews, intel endpoints |
| commerce | `/api` | Plans, subscriptions, billing, TaxShield invoices |
| practice | `/api` | Practice core: clients, tasks, engagements, workpapers, UDIN, portal dashboard (legacy), migration endpoints |
| mfa | `/api/auth/mfa` | TOTP MFA lifecycle |
| pilot | `/api` | Pilot firm/cohort/feedback |
| rbac | `/api/rbac` | Roles, members, assignments, templates, access logs |
| notices | `/api/practice/notices` | Notice tracker + dashboard + lifecycle |
| compliance | `/api/practice/compliance` | Rules registry + calendar/task generation |
| tally | `/api/practice/tally` | Preview/confirm/export/jobs/rollback/reconcile |
| migration | `/api/practice/migration` | Client bulk import (templates, preview, confirm, history) |
| comms | `/api/practice/comms` | Templates, send (mock), consent, logs, retries |
| statutory | `/api/practice/statutory` | `POST /generate`, `GET /history`, `GET /{id}`, `GET /{id}/download` |
| pro | `/api/practice/pro` | Vault, MCA, Advance Tax, Doc Intelligence, Portal 2.0 |

## Pro router endpoints (Phase 9–10)
```
POST/GET        /vault · GET /vault/expiring · POST /vault/{id}/reveal · DELETE /vault/{id}
POST/GET        /mca/entities · POST/GET /mca/filings
PATCH           /mca/filings/{id}/checklist · POST /mca/filings/{id}/complete
POST/GET        /advance-tax/schedules · POST /advance-tax/schedules/{id}/challans
POST            /doc-intel/from-text · POST /doc-intel/upload (multipart)
GET             /doc-intel · POST /doc-intel/{id}/confirm · POST /doc-intel/{id}/reject
GET             /portal/dashboard
POST            /portal/doc-requests · POST /portal/uploads (metadata) · POST /portal/uploads/file (bytes)
POST            /portal/engagement-letters · POST /portal/engagement-letters/{id}/approve
POST            /portal/reports · POST /portal/comments
```

## Authorization summary
Every route: authenticated user → plan feature gate → RBAC permission → tenant/client ACL → domain checks. Cross-tenant/cross-client probes return 403 + `ACCESS_DENIED` access log. Vault reveal additionally honours firm MFA policy.
