# 07 — Security Audit (Professional transformation)

**Scope:** RBAC/tenancy, vault crypto, portal sanitization, import parsers, session handling. Evidence: `test_rbac_security.py`, `test_pro_modules.py`, `test_personas_pro.py`, `test_security_audit.py`, `test_mfa.py` (live), live E2E.

## Verified controls
- **Backend-enforced authorization on every sensitive API** — plan gate + permission + tenant/client ACL; frontend hiding is never the control. Cross-tenant and cross-client probes → 403 + `ACCESS_DENIED` access log (tested for notices, tally, migration, comms, statutory, vault, MCA, advance tax, doc-intel, portal).
- **Privilege escalation** — viewer read-only set; client portal permission set excludes vault/statutory/notice-approval/MCA/tax-desk; maker-checker blocks self-approval (403).
- **Session management** — JWT `token_version` revocation, inactive-membership 403, login rate limiting.
- **Vault** — Fernet AES-128-CBC+HMAC with HKDF-derived keys; production fails closed without `VAULT_ENCRYPTION_KEY`; private-key/PKCS#12 material rejected; secrets masked in lists, never in logs/audit meta (test asserts secret absent from `audit_events`); reveal audited + MFA-policy aware.
- **Portal sanitization** — internal fields (`internal_note`, `realization_margin`, staff notes, critique…) recursively stripped; fee invoices whitelist-projected; two portal personas proven mutually invisible.
- **Import parsers** — Tally XML: XXE/DTD rejected, malformed/unsupported structures → clean 422. XLSX migration: zip-part XXE pre-scan (`Unsafe XML…`), size caps, upload type checks.
- **MFA** — TOTP lifecycle pre-existing (`test_mfa.py` live passes); privileged-role MFA policy flag honoured on vault reveal.
- **Backup/restore** — scripted backup covers new Professional collections (round-trip test).
- **Secrets hygiene** — no card fields accepted/stored (commerce rejects card payloads); mock providers only in dev/test config.

## Residual risks / recommendations (honest)
1. **MFA prioritization:** enforce MFA for firm_owner/managing_partner/partner before handling live customer data; currently policy-gated per firm.
2. **Object-level IDOR:** mitigated by org+ACL checks on Professional routers; legacy accounting routers rely on tenant query helpers — recommend a dedicated IDOR sweep before production.
3. **Vault key management:** rotate `VAULT_ENCRYPTION_KEY` with re-encryption runbook; store key outside the DB host.
4. **Dependency pinning:** `requirements.txt` pins are old (FastAPI 0.109-era) while dev env runs newer — lock and audit (`pip-audit`) before release.
5. **Rate limiting / WAF:** auth rate limit exists in-app; add edge limiting in production deployment.

**Verdict:** No critical findings in the Professional modules; authorization model is sound and test-covered. Production readiness conditional on MFA enforcement + dependency audit + backup-restore rehearsal on the target environment.
