# 01 — Updated Product Architecture

**Branch:** `feat/taxshield-professional` · **Status:** Implemented (verified against code)

## Stack (unchanged foundations)
- Frontend: Next.js (App Directory, TypeScript) — `frontend/`
- Backend: FastAPI + Motor (MongoDB) — `backend/app/`
- AuthN: JWT + bcrypt; TOTP MFA (`mfa_api.py`, pre-existing)
- Tests: pytest (offline mongomock-motor suites + live API suites), Playwright (scripts/e2e_pro_personas.py)

## Layering
```
frontend/src/app/practice/*        Professional desks (UI)
frontend/src/lib/api/*.ts          Typed API clients (notices, tally, migration,
                                   compliance, comms, statutory, pro)
backend/app/*_api.py              Routers: api, saas, commerce, practice, mfa,
                                   pilot, rbac, notices, compliance, tally,
                                   migration, comms, statutory, pro
backend/app/<domain>.py           Pure domain logic (deterministic, no AI):
                                   notices, compliance, tally_import, migration,
                                   comms, statutory_export, pro_modules, rbac,
                                   commerce (plans/billing), vault_crypto
backend/app/main.py               Router registration (all families wired)
```

## Cross-cutting concerns (every sensitive route)
1. **Plan gating** — `commerce.require_plan_feature("<key>")` dependency (backend-enforced, Phase 12 tiers).
2. **RBAC** — `rbac.require_permission("<perm>")` (12 canonical roles, permission templates, legacy aliases).
3. **Tenant + client ACL** — `TenantContext` (org, role, branch-ready `branch_id`, assigned clients/engagements), `check_client_access`.
4. **Audit** — `audit.log_event` (`audit_events`) + `rbac.record_access_log` (`access_logs`) for sensitive actions.
5. **Validation** — deterministic domain validators; no LLM involvement in any tax/statutory calculation.

## Positioning
TaxShield Professional is a **Tally companion** (file-based XML round-trip), not a Tally replacement and not a government filing channel. See `10_TALLY_INTEROPERABILITY_REPORT.md` and `08_STATUTORY...` (in `04_NEW_FEATURE_IMPLEMENTATION_REPORTS.md`).
