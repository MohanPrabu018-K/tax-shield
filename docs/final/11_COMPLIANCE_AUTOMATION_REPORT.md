# 11 — Compliance Automation Report

## Design
Versioned rules registry (`compliance.py`): every rule carries `rule_code`, `version`, domain (GST/TDS/ITR/ADVANCE_TAX/ROC/TAX_AUDIT), effective dating, `source_authority` provenance and required-document lists. Tasks are generated from client registrations + services + entity type + FY/period — not from hardcoded “current deadlines” presented as truth.

## Behaviour (verified by `test_compliance.py`)
- Registry seeds deterministically across all 6 domains; duplicate code+version rejected (unique index).
- Generation produces client-scoped tasks with due dates, assignee/reviewer, status, required documents, evidence fields and reminder history hooks (consumed by comms notice-reminder dispatch).
- Client ACL + plan gating (`compliance_calendar` in Starter+) enforced; cross-tenant probes denied.
- UI: live `/practice/calendar` (rebuilt against the API in this transformation).

## Notes
- MCA/ROC rule texts include explicit “verify on MCA portal” provenance; firms must review registry versions each FY (the registry is reviewable by design).
- Reminder delivery goes through the mock-default comms providers until configured.
