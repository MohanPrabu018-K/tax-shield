# Tally Interoperability Audit

**Distinction (unchanged, honest):** tested **file-based Tally XML interoperability** (import/export via XML files). **No live Tally Prime synchronization exists or is claimed.**

**Verified by `test_tally_roundtrip.py` + `test_tally_import.py` (passing post-upgrade):**
- Valid XML master + voucher import with preview → confirm flow.
- Ledger/voucher-type mapping; missing-ledger handling.
- Export of masters/vouchers; re-import verification; trial-balance reconciliation.
- Duplicate voucher detection; job history; rollback restores pre-import state.
- Malformed XML → clean 422; XXE/DTD payloads rejected; unsupported structures rejected; invalid dates/amounts/unbalanced vouchers flagged.
- RBAC client isolation + plan gating (import Starter+, export Professional+).

**Result:** File interoperability sound within documented envelope; limitations (gateway dialects beyond tested envelope, attachment payloads) as documented previously.
