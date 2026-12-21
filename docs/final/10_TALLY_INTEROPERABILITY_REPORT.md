# 10 — Tally Interoperability Report

**Supported:** file-based Tally XML exchange (import + export), the same mechanism used for Tally data movement. **Not supported / not claimed:** live/direct Tally Prime synchronization, TDL/custom-report ingestion, or any two-way real-time sync.

## Implemented (`tally_api.py` + `tally_import.py`)
- XML import: masters (ledgers/groups) and vouchers; preview before commit.
- Account/ledger mapping + voucher-type mapping; missing-ledger handling.
- Duplicate voucher detection; unbalanced voucher rejection/warnings; invalid date/amount validation; XXE/DTD rejection; unsupported-structure errors → clean 422 with details.
- Export of supported masters/vouchers; export job history; failure recovery via rollback (pre-import state restore verified).
- Re-import verification + trial-balance reconciliation report.

## Tested (`test_tally_roundtrip.py`, `test_tally_import.py`)
Full round-trip (import → trial balance → export → re-import → reconcile → rollback), malformed XML, XXE payload, unsupported structure, strict-mode errors, RBAC client isolation, plan gating (import: Starter+; export: Professional+).

## Limitations (documented honestly)
- Gateway/company-selection XML dialects beyond the tested envelope may need mapping extensions.
- Binary/attached-document voucher payloads are not round-tripped.
- Always validate the exported file by re-importing (built into the UI flow) before relying on it in Tally.
