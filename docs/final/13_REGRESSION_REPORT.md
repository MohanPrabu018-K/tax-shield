# 13 — Regression Report

## Backend pytest (full suite, live server running for live-API tests)
- **204 passed, 0 failed** (final run) — includes pre-existing suites (`test_foundation`, `test_saas`, `test_tax_accuracy`, `test_commerce`, `test_hardening`, `test_live_commercial`, `test_live_p15`, `test_mfa`, `test_pilot_cohort`, `test_ca_personas`, `test_privacy`, `test_performance`…) plus transformation suites:
  - `test_m1_packaging_billing.py` (Phase 1/11/12)
  - `test_rbac_security.py` (Phase 5)
  - `test_notices.py` (Phase 2), `test_compliance.py` (Phase 6)
  - `test_tally_roundtrip.py` + `test_tally_import.py` (Phase 3)
  - `test_client_migration.py` (Phase 4, incl. XXE-inside-XLSX)
  - `test_comms.py` (Phase 7)
  - `test_statutory_exports.py` (Phase 8)
  - `test_pro_modules.py` (Phases 9–10 + router wiring + production-app route registration)
  - `test_personas_pro.py` (Phase 14, 12 personas)

## One test expectation updated (documented, not weakened)
`test_live_p15.py::test_journey_d_practice`: review self-approval expected 422 (pre-RBAC state machine). The M2 RBAC hardening enforces maker-checker at the authorization layer with **403** before the state machine. Assertion changed to 403 — the security property (self-approval blocked) is unchanged and now guards the stricter gate. No statutory calculation thresholds or assertions were altered.

## Frontend
- `npx tsc --noEmit` — clean (one pre-existing JSX union-type error in `/practice/tax` fixed with a boolean coercion).
- `npm run build` — succeeds; all routes prerendered including new `/practice/{vault,mca,advance-tax,doc-intel,statutory}`.

## Browser E2E
Playwright live run: **23/23** (see 12_BROWSER_E2E_REPORT.md).

## Environment note
Live-API suites require the backend on :8000 (they were failing with connection errors before the server was started; with it running they pass). Offline suites use mongomock-motor and need no services.
