# Regression Results

| Suite | Result |
|---|---|
| Full pytest (`backend/tests/`, live server for live suites, isolated DB) | **212 passed / 0 failed** |
| Targeted Professional suites (rbac, pro, personas, statutory, tally, migration, comms, notices, compliance, m1 packaging) | 67 passed (earlier run) |
| Financial/tax set (tax_accuracy, foundation, saas, commerce, hardening, privacy, tally_import) | 81 passed |
| New hardening tests (`test_security_hardening_audit.py`) | 8 passed |
| Black-box security probes (`scripts/audit_blackbox.py`, live, isolated DB) | **28/28 passed** |
| Playwright browser E2E (`scripts/e2e_pro_personas.py`) | **23/23 passed** |
| TypeScript (`npx tsc --noEmit`) | PASS |
| Next.js production build (`npm run build`) | PASS |
| Backup/restore rehearsal | PASS (sealed verify + 70-collection count-identical restore) |

## Notes
- No assertions weakened. The only test-expectation change carried over from the transformation (maker-checker 403) predates this audit and is documented in `docs/final/13_REGRESSION_REPORT.md`.
- New tests added by this audit: admin-default, production-secret guard, vault MFA policy, backup-collection coverage (8 tests in `test_security_hardening_audit.py`).
- Live suites require backend on :8000 (started with explicit `ADMIN_EMAILS` test config per the secure provisioning path); isolated DBs dropped after runs. No production data involved.
