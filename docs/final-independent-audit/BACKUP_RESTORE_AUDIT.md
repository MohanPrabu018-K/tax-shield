# Backup & Restore Audit

**Rehearsal performed (isolated DBs `tax_shield_audit_bb` → `tax_shield_audit_restore`, both dropped after):**
1. Sealed backup created with `BACKUP_SEAL_SECRET` (HMAC-SHA256 manifest seal + per-file SHA-256).
2. Built-in verify: **OK** (counts + digests + seal).
3. Restore dry-run default confirmed (no writes) — then real restore with `--no-dry-run`.
4. Post-restore comparison: **all 70 source collections count-identical** (users 3, vault 1, notices 1, advance-tax 1, …), zero mismatches.
5. Production safeguard verified in code: restore refuses same-DB overwrite without `--force`; verify gates restore (tampered backup → ValueError path).

**Defect found & fixed (D-03, P2):** `scripts/backup.py` COLLECTIONS omitted `portal_uploads` and `delivered_reports` (Phase-10 collections) — backups would have silently dropped them. Fixed + regression test enumerating every Professional-API collection against the backup list. Rehearsal above ran **after** the fix (both collections present in manifest with count 0 at rehearsal time, correctly included).

**Indexes:** creation in `database.py` connect path (unique constraints on assignments, rules, billing invoices, subscriptions); verified by design inspection + suite seeding. No migration ran against any non-test database during this audit.
