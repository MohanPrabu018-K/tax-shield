# API Authorization Audit

**Route inventory (independently counted via `app.main.app.routes`):** 301 API route objects, 0 duplicate method+path registrations. (Prior report's "307" counted total route objects incl. docs/openapi; corrected here — P3 documentation fix.)

**Black-box probes** (`scripts/audit_blackbox.py`, live server, isolated DB `tax_shield_audit_bb`, results in `blackbox_results.json`): **28/28 passed**, including:
- Unauthenticated → 401/403 on vault, MCA, advance-tax, doc-intel, portal, statutory history, notices dashboard, admin users, clients.
- Expired JWT → 401; wrong-key JWT → 401; hand-crafted `alg=none` JWT → 401 (decode pins `algorithms=[HS256]` in `auth.py`).
- Session revocation via `token_version` (suite-covered, `test_rbac_security.py`).

**RBAC/ACL (suite-verified, 67 targeted tests passed):** 12 canonical roles + templates; `require_permission` + `check_client_access` + `require_plan_feature` composed on Professional routers; maker-checker blocks self-approval (403); viewer read-only; privilege-escalation probes denied with `ACCESS_DENIED` access logs.

**Findings:** D-01/D-02 in defect register (fixed). No unauthenticated or escalation path found in Professional routers. Legacy accounting routers rely on tenant-query helpers — covered by live tenant-isolation tests; a dedicated legacy IDOR sweep remains a staging-hardening recommendation (no defect reproduced).
