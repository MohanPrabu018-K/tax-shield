# 09 — Tax Calculation Validation Report

Rule: statutory calculations stay deterministic and rule-based (`rules.py` versioned registry + `analysis.py` engine). No AI/LLM participates in any computation — verified by code inspection (statutory_export imports only the deterministic engine/rule registry).

Evidence:
- `test_tax_accuracy.py` — pre-existing computation fixtures pass unchanged.
- `test_statutory_exports.py` — ITR fixture: salary 12,00,000 + other 50,000 → GrossTotalIncome 12,50,000; invalid PAN → `VALIDATION_FAILED` with coded errors, file not downloadable as validated draft; GSTR-1 domain gate enforced (GST specialist cannot generate ITR and vice versa).
- Advance-tax schedule maths unit-tested (15/45/75/100 cumulative; presumptive single instalment).
- Compliance registry carries provenance + version per rule (`test_compliance.py` seeds all 6 domains).

**Not verified / not claimed:** portal schema certification for any export (labels remain `VALIDATED_DRAFT_ONLY`); 234B/234C interest quantification (flagged only); any due-date currency beyond registry provenance notes.

**Changes made to calculations in this transformation:** none. One test expectation updated (`test_live_p15` maker-checker 422→403) reflects authorization-layer ordering, not calculation logic — documented in 13_REGRESSION_REPORT.
