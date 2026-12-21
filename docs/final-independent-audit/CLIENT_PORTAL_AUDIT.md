# Client Portal Audit

**Verified (suites + live Playwright):**
- Authentication & scoping: client-role users resolve only their linked workspace (`client_user_id`/assignment/email); unlinked portal users → 403 (suite + black-box).
- Business Client vs Individual Taxpayer isolation: two client personas each see only their own client (dedicated persona test, passing).
- Document requests & uploads: staff-created requests appear for the owning client; byte uploads stored via sanitized filenames + `check_upload` (type/size); request marked received.
- Compliance status: derived live from assigned tasks (upcoming/overdue), explicitly not asserted as filing status.
- Fee visibility: practice invoices whitelist-projected (number/amounts/status/dates only).
- Report delivery, engagement letters (in-app approval recorded; legal-e-signature disclaimer enforced server-side), comments + communication history — all client-scoped.
- Internal-field stripping: `sanitize_client_view` recursively drops internal notes/margins/critique fields (unit + API tests; black-box secret-note probe passes).

**Live evidence:** Playwright portal screenshot shows real synthetic client data with honest empty states; legacy hardcoded mock filings absent (asserted in E2E).

**Result:** No cross-client leakage reproduced. Portal uploads metadata is now also backup-covered (D-03 fix).
