# Multi-Tenant Isolation Audit

**Black-box (fresh probes, two independent firms A/B on live server):** all cross-tenant attempts rejected server-side —
- B fetch A's client (360) → 403/404 ✔
- B fetch A's invoice → 403/404 ✔
- B download A's document → 403/404, bytes never returned ✔
- B fetch A's notice → 403/404 ✔
- B reveal A's vault secret → 403/404, nothing leaked ✔; B's vault list contains none of A's entries ✔
- B advance-tax list isolated from A's schedules ✔

**Suite evidence:** `test_rbac_security.py`, `test_notices.py`, `test_tally_roundtrip.py`, `test_comms.py`, `test_client_migration.py`, `test_pro_modules.py`, `test_personas_pro.py` (Business Client vs Individual Taxpayer mutual invisibility), live `test_tenant_isolation_live` — all passing in the 212-test run.

**Mechanism verified:** organization scoping (`_org_match` string/ObjectId-tolerant) + `check_client_access` (firm-wide vs assigned-client roles) + portal sanitization. Denials write `ACCESS_DENIED` access-log entries.

**Result:** No cross-tenant or cross-client data exposure reproduced. **P0/P1 tenant findings: none.**
