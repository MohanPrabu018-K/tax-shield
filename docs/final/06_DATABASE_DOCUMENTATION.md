# 06 — Updated Database Documentation

MongoDB via Motor. Indexes are created in `backend/app/database.py` (`connect_to_mongo`). DB name from `MONGODB_DB_NAME` (default `tax_shield`).

## Pre-existing collections (preserved)
users, organizations*, memberships*, subscriptions, clients, tasks, doc_requests, engagements, workpapers, udin_records, practice_invoices/receipts, invoices, transactions, documents, audit_events, billing_invoices, support_tickets, consents, password_resets, pilot_firms, user_feedback, month_closes … (*organizations/memberships/client_assignments/engagement_assignments/access_logs added by RBAC phase).

## Professional collections
| Collection | Key indexes | Notes |
|---|---|---|
| branches | (organization_id, code) unique | Architecture retained; UI deferred |
| client_assignments / engagement_assignments | (org, client/engagement, user) unique | ACL source of truth |
| access_logs | (org, created_at desc), (user, created_at desc) | RBAC denials + sensitive actions |
| notices / notice_activities | (org, client, status), (org, reply_deadline), (org, reference_number); activities (notice_id, created_at) | Phase 2 |
| tally_jobs | (org, client, created_at desc) | Import/export jobs + rollback |
| migration_jobs | (org, created_at desc) | Bulk client import history |
| compliance_rules | (rule_code, version) unique | Versioned registry w/ provenance |
| communication_logs / communication_preferences | (org, client, created_at desc) unique prefs | Mock-provider delivery + consent |
| statutory_exports | (org, client, export_type, created_at desc) | Payload + validation + source_refs |
| dsc_vault | (org, expiry_date), (org, client_id) | `secret_encrypted` only; masked copies; never logged |
| mca_entities / mca_filings | (org, client) unique entity; (org, client, FY) filings | Phase 9.2 |
| advance_tax_schedules | (org, client, financial_year) unique | Instalments + challan records embedded |
| doc_extractions | (org, document_id) | Draft→confirmed fields + corrections |
| engagement_letters / portal_comments / portal_uploads / delivered_reports | (org, client, created_at desc) | Phase 10 |
| api_keys / webhooks | (org, active) | Enterprise scaffolding |

## Integrity rules
- No silent overwrites on migration (409/skip); statutory exports immutable once generated (new generation = new record); vault revoke nulls encrypted secret in the same update.
-org-scoping: every Professional query filters by organization (string/ObjectId tolerant `_org_match`) plus client ACL.
