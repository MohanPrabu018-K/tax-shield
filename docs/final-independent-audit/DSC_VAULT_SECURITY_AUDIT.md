# DSC Vault Security Audit

**Verified:**
- Encryption at rest: Fernet (AES-128-CBC + HMAC-SHA256) with HKDF-SHA256-derived keys (`vault_crypto.py`).
- Masked listing: list/get responses expose only `secret_masked`; ciphertext and plaintext never serialized (black-box probe: create response contains neither).
- Authorized reveal: `vault:unlock` permission + plan gate (Enterprise `dsc_vault`) + client ACL; one-time return; `VAULT_SECRET_REVEALED` audit + access log written **without** the secret (suite asserts secret absent from all `audit_events`).
- **MFA policy (new test added this audit):** org `require_mfa_for_privileged_roles=true` + privileged user without MFA → reveal 403 `MFA_REQUIRED`; with MFA enabled → 200. Previously this path had no direct test.
- Expiry reminders: 30/90-day buckets + `/vault/expiring` endpoint (suite-verified).
- Private-key rejection: PEM/PKCS#12 patterns rejected at write (422).
- Production key config: missing `VAULT_ENCRYPTION_KEY` in production fails closed (RuntimeError) — re-verified by new hardening test.
- Cross-tenant reveal/list blocked (black-box probes ✔).

**Residual:** key rotation requires re-encryption runbook (documented in 07_SECURITY_AUDIT of prior deliverables); dev mode derives key from JWT secret by design — production guard now also covers SECRET_KEY (D-02).
