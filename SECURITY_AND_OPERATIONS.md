# Security & Operations — TaxShield Professional

## Security architecture (summary)

Defense in depth, all enforced **server-side**: JWT authentication → plan feature gate → RBAC permission → tenant/client ACL → domain validation → audit trail. Frontend visibility rules are cosmetic only. Denials write `ACCESS_DENIED` access-log entries. Verified by offline suites, 12-persona tests, and live black-box probes (28/28: unauthenticated, expired/wrong-key/alg-none JWTs, cross-tenant client/invoice/document/notice/vault access, default-admin registration).

## Authentication & authorization

- Passwords: bcrypt. JWTs: HS256 pinned at decode, `exp` enforced, `token_version` binding (logout-all revokes all sessions). Login/register rate-limited (`AUTH_RATE_LIMIT` per window).
- RBAC: 12 canonical roles + templates + allow-listed custom permissions; firm-wide vs assigned-client scoping; maker–checker blocks self-approval (403).
- Platform admins: **only** via explicit `ADMIN_EMAILS` env provisioning (or `is_admin` flag). There is deliberately **no shipped default admin** — registration is open, so a default would mint admins. (Defect fixed in final audit, D-01.)

## MFA requirements

TOTP MFA is implemented (`/api/auth/mfa`, PyOTP + QR). Firms can set `require_mfa_for_privileged_roles` — privileged roles (owner/managing partner/partner/practice admin) without MFA are then blocked from gated operations (e.g. vault reveal returns `MFA_REQUIRED`). **Production recommendation: enable this policy** and require MFA enrolment for all privileged accounts before handling live client data.

## Encryption

- Vault secrets: Fernet (AES-128-CBC + HMAC-SHA256) with HKDF-SHA256 key derivation (`backend/app/vault_crypto.py`).
- Backups: per-file SHA-256 manifest + optional HMAC-SHA256 seal (`BACKUP_SEAL_SECRET`).
- Transport: terminate TLS at the edge in production (Dockerfile/compose are local/pilot topology).

## DSC Vault security

- Secrets encrypted at rest, **masked** in every listing/serialization; reveal is one-time, permission-gated (`vault:unlock`), MFA-policy-aware, and audit-logged **without** the secret ever entering logs/audit meta (test-asserted).
- Raw private-key/PKCS#12 material is **rejected at write time** — DSC keys belong on the hardware token and are never stored by TaxShield.
- Expiry tracking with 30/90-day reminders; revoke destroys the stored secret immediately.
- `VAULT_ENCRYPTION_KEY` is **required in production** (fail-closed); rotate with a re-encryption runbook (operator procedure, not automated).

## Secrets management

- Required in production: `SECRET_KEY` (≥32 random chars — startup **refuses** the public dev default or short values), `VAULT_ENCRYPTION_KEY`, `BACKUP_SEAL_SECRET`, `MONGODB_URL`, `FRONTEND_URL`, `ADMIN_EMAILS` (explicit list or empty).
- Generate with `python -c "import secrets; print(secrets.token_hex(32))"`. Store outside the repo (secret manager/env injection); `.env` files are gitignored; `backend/scripts/scan_secrets.py` scans tracked files. Rotate `SECRET_KEY` ⇒ restart ⇒ users re-login (token_version-safe).

## Backup and restore

```bash
cd backend
python scripts/backup.py --db tax_shield --out backups/        # sealed (BACKUP_SEAL_SECRET) + verified
python scripts/backup.py --verify backups/<dir>
python scripts/restore.py backups/<dir> --db tax_shield_restored --dry-run   # always dry-run first
python scripts/restore.py backups/<dir> --db tax_shield_restored --no-dry-run
```

Restore refuses same-DB overwrite without `--force` and fails on verification errors. Coverage includes every Professional collection (test-enforced) + `uploads/` mirror. Retention: financial/tax records per applicable law (never delete to save storage); billing invoices 7y; audit events ≥24m; security logs ≥12m. Disaster recovery: restore Mongo + uploads → verify counts → smoke dashboard → run suites; RPO ≈ backup interval, RTO ≈ 1h local mode. Rehearse restores quarterly on an isolated DB (performed in final audit: 70 collections count-identical).

## Logging and audit trails

`audit_events` (domain actions) + `access_logs` (RBAC denials, vault reveals, logins) with request IDs; sensitive values (secrets/passwords/tokens) are never logged (grep-verified + test-asserted for vault). Admin audit viewer: `GET /api/admin/audit`.

## Rate limiting

In-app auth rate limiting (`AUTH_RATE_LIMIT` / `AUTH_RATE_WINDOW_SECONDS`, default generous for E2E). **Production:** add edge/WAF rate limiting in front of `/api/auth/*` and upload endpoints.

## Production hardening checklist

- [ ] Set strong `SECRET_KEY`, `VAULT_ENCRYPTION_KEY`, `BACKUP_SEAL_SECRET` via secret manager; confirm production start-up guards pass.
- [ ] Provision `ADMIN_EMAILS` explicitly (or leave empty and use `is_admin` flag); audit the list.
- [ ] Enable `require_mfa_for_privileged_roles`; enrol all privileged users in MFA.
- [ ] Persistent MongoDB (never the test memory server); TLS everywhere; `FRONTEND_URL` = real origin (CORS is single-origin by design).
- [ ] Nightly sealed backups + quarterly restore rehearsal; alert on verify failures.
- [ ] Configure real comms/payment providers in staging and re-run live suites before enabling (defaults are mocks).
- [ ] Dependency posture: `pip-audit` + `npm audit` in CI; see Known limitations for current residuals.

## Deployment

```bash
git pull
cd backend && pip install -r requirements.txt
cd ../frontend && npm ci && npm run build
docker compose -f docker-compose.prod.yml up -d --build
```

Health: `GET /health` (liveness), `GET /ready` (DB readiness), `GET /api/admin/health` (admin). Rollback: checkout last-good commit + rebuild; data rollback via verified sealed-backup restore; record an incident (`POST /api/admin/incidents`).

## Known security limitations (honest residuals)

1. **Starlette advisories** (0.46.2 line): fixes require a FastAPI upgrade pass — starlette 1.x changes route introspection (`_IncludedRouter`), so this needs a compatibility-tested upgrade, tracked as a release blocker for production promotion (staging acceptable).
2. **python-jose / ecdsa advisories with no fix version** at last audit: exposure limited (HS256-only decode; ecdsa path unused). Monitor upstream; consider migrating JWT handling to PyJWT in a future hardening pass.
3. **Frontend dev-tooling advisories** (`mongodb-memory-server` chain, removed as unused in cleanup; remaining items are dev-only).
4. Single uvicorn worker pilot topology; add workers/caching + edge rate limiting before multi-tenant growth.
5. Legacy accounting routers rely on tenant-query helpers (verified by live isolation tests); a dedicated legacy IDOR sweep is recommended before production.
