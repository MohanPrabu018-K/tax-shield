from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from app.config import settings


class Database:
    client: AsyncIOMotorClient = None
    db: AsyncIOMotorDatabase = None


db = Database()


async def get_database() -> AsyncIOMotorDatabase:
    return db.db


async def connect_to_mongo():
    db.client = AsyncIOMotorClient(settings.MONGODB_URL)
    db.db = db.client[settings.MONGODB_DB_NAME]
    await create_indexes()


async def close_mongo_connection():
    if db.client:
        db.client.close()


async def create_indexes(database: AsyncIOMotorDatabase | None = None):
    database = database if database is not None else db.db
    await database.users.create_index("email", unique=True)
    await database.transactions.create_index([("user_id", 1), ("date", -1)])
    await database.transactions.create_index([("user_id", 1), ("transaction_type", 1)])
    await database.documents.create_index([("user_id", 1), ("financial_year", 1)])
    await database.obligations.create_index([("user_id", 1), ("status", 1)])
    await database.obligations.create_index([("user_id", 1), ("title", 1)])
    await database.deadlines.create_index([("user_id", 1), ("due_date", 1)])
    await database.deadlines.create_index([("user_id", 1), ("title", 1), ("due_date", 1)])
    await database.scenarios.create_index([("user_id", 1), ("created_at", -1)])
    await database.investments.create_index([("user_id", 1), ("created_at", -1)])
    await database.deductions.create_index([("user_id", 1), ("financial_year", 1)])
    await database.tax_payments.create_index([("user_id", 1), ("payment_date", -1)])
    await database.ais_records.create_index([("user_id", 1), ("financial_year", 1)])
    await database.form26as_records.create_index([("user_id", 1), ("financial_year", 1)])
    await database.chat_messages.create_index([("user_id", 1), ("created_at", -1)])

    # Phase 1 foundation collections.
    await database.audit_events.create_index([("user_id", 1), ("created_at", -1)])
    await database.audit_events.create_index([("action", 1), ("created_at", -1)])
    await database.audit_events.create_index([("organization_id", 1), ("created_at", -1)])
    await database.tax_rules.create_index([("domain", 1), ("version", 1)], unique=True)
    await database.organizations.create_index([("name", 1)])
    await database.organizations.create_index([("icai_frn", 1)], sparse=True)
    await database.memberships.create_index([("organization_id", 1), ("user_id", 1)], unique=True)
    await database.memberships.create_index([("user_id", 1)])
    await database.notifications.create_index([("user_id", 1), ("created_at", -1)])

    # Phases 3-13 collections.
    await database.accounts.create_index([("user_id", 1), ("code", 1)], unique=True)
    await database.journals.create_index([("user_id", 1), ("date", -1)])
    await database.journals.create_index(
        [("user_id", 1), ("idempotency_key", 1)], unique=True, sparse=True
    )
    await database.parties.create_index([("user_id", 1), ("kind", 1), ("name", 1)])
    await database.invoices.create_index([("user_id", 1), ("date", -1)])
    await database.invoices.create_index([("user_id", 1), ("number", 1)], unique=True)
    await database.counters.create_index([("user_id", 1), ("prefix", 1)], unique=True)
    await database.counters.create_index(
        [("firm_id", 1), ("scope_id", 1), ("prefix", 1), ("fy", 1)],
        unique=True,
        partialFilterExpression={"firm_id": {"$exists": True}},
    )
    await database.tds_records.create_index([("user_id", 1), ("date", -1)])
    await database.products.create_index([("user_id", 1), ("sku", 1)], unique=True)
    await database.stock_moves.create_index([("user_id", 1), ("product_id", 1)])
    await database.clients.create_index([("user_id", 1), ("name", 1)])
    await database.clients.create_index([("organization_id", 1), ("pan", 1)])
    await database.clients.create_index([("organization_id", 1), ("gstin", 1)])
    await database.clients.create_index([("organization_id", 1), ("status", 1)])
    await database.tasks.create_index([("user_id", 1), ("status", 1)])
    await database.tasks.create_index([("organization_id", 1), ("client_id", 1), ("status", 1)])
    await database.doc_requests.create_index([("user_id", 1), ("status", 1)])
    await database.doc_requests.create_index([("organization_id", 1), ("client_id", 1), ("status", 1)])
    await database.reviews.create_index([("user_id", 1), ("state", 1)])
    await database.reviews.create_index([("organization_id", 1), ("status", 1)])
    await database.doc_links.create_index([("user_id", 1), ("event", 1)])

    # Existing practice & pilot collections (previously unindexed).
    await database.practice_profiles.create_index(
        [("organization_id", 1)],
        unique=True,
        partialFilterExpression={"organization_id": {"$exists": True}},
    )
    await database.practice_profiles.create_index([("user_id", 1)])
    await database.leads.create_index([("organization_id", 1), ("created_at", -1)])
    await database.leads.create_index([("user_id", 1), ("created_at", -1)])
    await database.engagements.create_index([("organization_id", 1), ("created_at", -1)])
    await database.engagements.create_index([("user_id", 1), ("client_id", 1)])
    await database.workpapers.create_index([("organization_id", 1), ("created_at", -1)])
    await database.workpapers.create_index([("user_id", 1), ("client_id", 1)])
    await database.gst_source_records.create_index([("organization_id", 1), ("client_id", 1), ("source_type", 1), ("created_at", -1)])
    await database.gst_reconciliation_runs.create_index([("organization_id", 1), ("client_id", 1), ("created_at", -1)])
    await database.audit_checklists.create_index([("organization_id", 1), ("created_at", -1)])
    await database.audit_checklists.create_index([("user_id", 1), ("client_id", 1)])
    await database.udin_records.create_index([("organization_id", 1), ("created_at", -1)])
    await database.udin_records.create_index([("user_id", 1), ("created_at", -1)])
    await database.practice_invoices.create_index([("organization_id", 1), ("created_at", -1)])
    await database.practice_invoices.create_index([("user_id", 1), ("client_id", 1)])
    await database.practice_receipts.create_index([("organization_id", 1), ("created_at", -1)])
    await database.practice_receipts.create_index([("user_id", 1), ("client_id", 1)])
    await database.month_closes.create_index([("organization_id", 1), ("created_at", -1)])
    await database.month_closes.create_index([("user_id", 1), ("created_at", -1)])
    await database.pilot_firms.create_index([("user_id", 1), ("created_at", -1)])
    await database.user_feedback.create_index([("user_id", 1), ("created_at", -1)])

    # Commercial collections.
    await database.subscriptions.create_index([("user_id", 1)], unique=True)
    await database.subscriptions.create_index([("organization_id", 1)], sparse=True)
    await database.password_resets.create_index([("digest", 1)], unique=True)
    await database.consents.create_index([("user_id", 1), ("purpose", 1)], unique=True)
    await database.support_tickets.create_index([("user_id", 1), ("status", 1)])
    await database.incidents.create_index([("status", 1), ("created_at", -1)])
    await database.billing_invoices.create_index([("organization_id", 1), ("issued_at", -1)])
    await database.billing_invoices.create_index([("user_id", 1), ("issued_at", -1)])
    await database.billing_invoices.create_index([("invoice_number", 1)], unique=True)

    # TaxShield Professional new collections (SPEC §4.2).
    await database.branches.create_index([("organization_id", 1), ("code", 1)], unique=True)
    await database.client_assignments.create_index(
        [("organization_id", 1), ("client_id", 1), ("user_id", 1)], unique=True
    )
    await database.client_assignments.create_index([("user_id", 1), ("client_id", 1)])
    await database.engagement_assignments.create_index(
        [("organization_id", 1), ("engagement_id", 1), ("user_id", 1)], unique=True
    )
    await database.access_logs.create_index([("organization_id", 1), ("created_at", -1)])
    await database.access_logs.create_index([("user_id", 1), ("created_at", -1)])

    await database.notices.create_index([("organization_id", 1), ("client_id", 1), ("status", 1)])
    await database.notices.create_index([("organization_id", 1), ("reply_deadline", 1)])
    await database.notices.create_index([("organization_id", 1), ("reference_number", 1)])
    await database.notice_activities.create_index([("notice_id", 1), ("created_at", -1)])

    await database.tally_jobs.create_index([("organization_id", 1), ("client_id", 1), ("created_at", -1)])
    await database.migration_jobs.create_index([("organization_id", 1), ("created_at", -1)])
    await database.compliance_rules.create_index([("rule_code", 1), ("version", 1)], unique=True)

    await database.communication_logs.create_index(
        [("organization_id", 1), ("client_id", 1), ("created_at", -1)]
    )
    await database.communication_logs.create_index([("status", 1), ("created_at", -1)])
    await database.communication_preferences.create_index(
        [("organization_id", 1), ("client_id", 1)], unique=True
    )

    await database.statutory_exports.create_index(
        [("organization_id", 1), ("client_id", 1), ("export_type", 1), ("created_at", -1)]
    )
    await database.dsc_vault.create_index([("organization_id", 1), ("expiry_date", 1)])
    await database.dsc_vault.create_index([("organization_id", 1), ("client_id", 1)])
    await database.mca_entities.create_index([("organization_id", 1), ("client_id", 1)], unique=True)
    await database.mca_filings.create_index([("organization_id", 1), ("client_id", 1), ("financial_year", 1)])
    await database.advance_tax_schedules.create_index(
        [("organization_id", 1), ("client_id", 1), ("financial_year", 1)], unique=True
    )
    await database.doc_extractions.create_index([("organization_id", 1), ("document_id", 1)])
    await database.engagement_letters.create_index([("organization_id", 1), ("client_id", 1)])
    await database.portal_comments.create_index([("organization_id", 1), ("client_id", 1), ("created_at", -1)])
    await database.portal_uploads.create_index([("organization_id", 1), ("client_id", 1), ("created_at", -1)])
    await database.delivered_reports.create_index([("organization_id", 1), ("client_id", 1), ("delivered_at", -1)])
    await database.api_keys.create_index([("organization_id", 1), ("active", 1)])
    await database.webhooks.create_index([("organization_id", 1), ("active", 1)])
