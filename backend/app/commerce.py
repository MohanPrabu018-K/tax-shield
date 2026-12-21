"""Commercial domain: plans, packaging, entitlements, billing, support, privacy ops.

Zero paid dependencies. Provider abstraction with `manual` (human-activated),
`test` (clearly-labelled dev adapter), and `mock_gateway` (deterministic mock
payment gateway generating TaxShield GST billing invoices; never stores card/CVV).
All money in INR paise-integers where stored; display formatting is frontend.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.config import settings
from app.tax_periods import current_fy

# ---------------- plans, packaging & entitlements ----------------

STARTER_FEATURES = [
    "transactions",
    "invoices_basic",
    "dashboard",
    "assistant",
    "gst",
    "pos",
    # TaxShield Professional Starter tier features (Phase 12)
    "clients",
    "practice_dashboard",
    "tasks",
    "compliance_calendar",
    "documents",
    "gst_basic",
    "tds_basic",
    "tally_import",
]

PROFESSIONAL_FEATURES = STARTER_FEATURES + [
    "tds",
    "inventory",
    "intelligence",
    "api",
    "ca_workspace",
    # TaxShield Professional tier features (Phase 12)
    "notices",
    "income_tax_desk",
    "audit_workpapers",
    "maker_checker",
    "gst_advanced_recon",
    "client_portal",
    "notifications",
    "tally_export",
    "practice_finance",
    "bulk_migration",
    "statutory_exports",
    "advance_tax",
    "doc_intelligence",
]

ENTERPRISE_FEATURES = PROFESSIONAL_FEATURES + [
    # TaxShield Professional Enterprise tier features (Phase 12)
    "advanced_permissions",
    "multi_branch",
    "white_label",
    "public_api",
    "webhooks",
    "advanced_reporting",
    "enterprise_security",
    "dsc_vault",
    "mca_tracker",
]

PLANS = {
    "free": {
        "name": "Free",
        "price_inr": 0,
        "interval": None,
        "features": ["transactions", "invoices_basic", "dashboard", "assistant"],
        "limits": {
            "transactions": 1000,
            "invoices": 100,
            "documents": 100,
            "clients": 5,
            "products": 50,
            "seats": 1,
            "storage_bytes": 100 * 1024 * 1024,
            "assistant_per_day": 100,
        },
    },
    "starter": {
        "name": "Starter",
        "price_inr": 49900,
        "interval": "monthly",
        "features": list(STARTER_FEATURES),
        "limits": {
            "transactions": 10000,
            "invoices": 1000,
            "documents": 1000,
            "clients": 25,
            "products": 500,
            "seats": 3,
            "storage_bytes": 1024 * 1024 * 1024,  # 1 GiB
            "assistant_per_day": 500,
        },
    },
    "professional": {
        "name": "Professional",
        "price_inr": 249900,
        "interval": "monthly",
        "features": list(PROFESSIONAL_FEATURES),
        "limits": {
            "transactions": 250000,
            "invoices": 25000,
            "documents": 25000,
            "clients": 250,
            "products": 10000,
            "seats": 15,
            "storage_bytes": 25 * 1024 * 1024 * 1024,  # 25 GiB
            "assistant_per_day": 5000,
        },
    },
    "enterprise": {
        "name": "Enterprise",
        "price_inr": 799900,
        "interval": "monthly",
        "features": list(ENTERPRISE_FEATURES),
        "limits": {
            "transactions": 1000000,
            "invoices": 100000,
            "documents": 100000,
            "clients": 5000,
            "products": 50000,
            "seats": 100,
            "storage_bytes": 250 * 1024 * 1024 * 1024,  # 250 GiB
            "assistant_per_day": 10000,
        },
    },
    # Legacy plan entries preserved for backward test & subscriber compatibility
    "business": {
        "name": "Business",
        "price_inr": 149900,
        "interval": "monthly",
        "features": list(PROFESSIONAL_FEATURES),
        "limits": {
            "transactions": 100000,
            "invoices": 10000,
            "documents": 10000,
            "clients": 200,
            "products": 5000,
            "seats": 10,
            "storage_bytes": 10 * 1024 * 1024 * 1024,
            "assistant_per_day": 2000,
        },
    },
    "pro": {
        "name": "Pro",
        "price_inr": 399900,
        "interval": "monthly",
        "features": list(PROFESSIONAL_FEATURES),
        "limits": {
            "transactions": 1000000,
            "invoices": 100000,
            "documents": 100000,
            "clients": 2000,
            "products": 50000,
            "seats": 25,
            "storage_bytes": 100 * 1024 * 1024 * 1024,
            "assistant_per_day": 10000,
        },
    },
    "ca": {
        "name": "CA / Accountant",
        "price_inr": 999900,
        "interval": "monthly",
        "features": list(ENTERPRISE_FEATURES),
        "limits": {
            "transactions": 1000000,
            "invoices": 100000,
            "documents": 100000,
            "clients": 5000,
            "products": 50000,
            "seats": 100,
            "storage_bytes": 100 * 1024 * 1024 * 1024,
            "assistant_per_day": 10000,
        },
    },
}

PLAN_RANK = {
    "free": 0,
    "starter": 1,
    "business": 2,
    "pro": 2,
    "professional": 2,
    "ca": 3,
    "enterprise": 3,
}

# collection counted per limit key
LIMIT_COLLECTIONS = {
    "transactions": "transactions",
    "invoices": "invoices",
    "documents": "documents",
    "clients": "clients",
    "products": "products",
}

TRIAL_DAYS = 14

FORBIDDEN_CARD_FIELDS = {
    "card_number",
    "card_no",
    "cardnumber",
    "cvv",
    "cvc",
    "cvv2",
    "expiry",
    "card_expiry",
    "exp_month",
    "exp_year",
    "card_holder",
    "card",
    "debit_card",
    "credit_card",
}


def plan_ids() -> list[str]:
    return list(PLANS.keys())


def normalize_plan_id(plan_id: str) -> str:
    raw = (plan_id or "").strip().lower()
    if raw not in PLANS:
        raise ValueError(f"Unknown plan {plan_id}")
    return raw


def canonical_tier(plan_id: str) -> str:
    norm = normalize_plan_id(plan_id)
    if norm in ("business", "pro"):
        return "professional"
    if norm == "ca":
        return "enterprise"
    return norm


def get_plan(plan_id: str) -> dict:
    norm = normalize_plan_id(plan_id)
    return PLANS[norm]


def _parse_dt(val) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None) if val.tzinfo is not None else val
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    except Exception:
        return None


async def resolve_organization(db, user_id, organization_id=None) -> Optional[dict]:
    """Resolve organization record via explicit organization_id, membership, or owner_user_id."""
    if organization_id is not None:
        org = await db.organizations.find_one({"_id": organization_id})
        if org:
            return org
    mem = await db.memberships.find_one(
        {"user_id": {"$in": [user_id, str(user_id)]}, "active": {"$ne": False}}
    )
    if mem and mem.get("organization_id") is not None:
        org = await db.organizations.find_one({"_id": mem["organization_id"]})
        if org:
            return org
    org = await db.organizations.find_one({"owner_user_id": {"$in": [user_id, str(user_id)]}})
    return org


async def get_subscription(db, user_id, organization_id=None):
    sub = None
    if organization_id is not None:
        sub = await db.subscriptions.find_one({"organization_id": organization_id})
    if not sub:
        sub = await db.subscriptions.find_one({"user_id": user_id})
    if sub:
        return sub
    now = datetime.utcnow()
    sub = {
        "user_id": user_id,
        "plan": "free",
        "status": "ACTIVE",
        "trial_ends_at": None,
        "current_period_end": None,
        "provider": "manual",
        "created_at": now,
        "updated_at": now,
        "history": [{"at": now, "event": "created", "plan": "free"}],
    }
    if organization_id is not None:
        sub["organization_id"] = organization_id
    await db.subscriptions.insert_one(sub)
    return sub


def _effective_plan(sub: dict) -> str:
    if sub.get("status") in ("CANCELLED", "EXPIRED", "SUSPENDED"):
        return "free"
    if sub.get("status") == "TRIAL" and sub.get("trial_ends_at"):
        exp = _parse_dt(sub.get("trial_ends_at"))
        if exp is not None and datetime.utcnow() > exp:
            return "free"
    return sub.get("plan", "free")


def _is_untouched_default_free(sub: dict) -> bool:
    if sub.get("plan") != "free" or sub.get("status") != "ACTIVE":
        return False
    if sub.get("explicit_plan"):
        return False
    history = sub.get("history") or []
    return all(h.get("event") == "created" for h in history)


async def _org_in_evaluation_window(db, user_id, sub: dict, organization_id=None) -> bool:
    if not _is_untouched_default_free(sub):
        return False
    org = await resolve_organization(db, user_id, organization_id=organization_id)
    if not org or not org.get("trial_ends_at"):
        return False
    trial_end = _parse_dt(org.get("trial_ends_at"))
    return trial_end is not None and datetime.utcnow() <= trial_end


async def entitlement(db, user_id, organization_id=None) -> dict:
    sub = await get_subscription(db, user_id, organization_id=organization_id)
    plan_id = _effective_plan(sub)
    plan = get_plan(plan_id)
    usage = {}
    org = await resolve_organization(db, user_id, organization_id=organization_id)
    org_id = org["_id"] if org else organization_id

    for key, coll in LIMIT_COLLECTIONS.items():
        if key == "clients" and org_id is not None:
            usage[key] = await db[coll].count_documents(
                {"$or": [{"organization_id": org_id}, {"user_id": user_id}]}
            )
        else:
            usage[key] = await db[coll].count_documents({"user_id": user_id})

    if org_id is not None:
        seat_count = await db.memberships.count_documents(
            {"organization_id": org_id, "active": {"$ne": False}}
        )
        usage["seats"] = max(int(seat_count), 1)
    else:
        usage["seats"] = 1

    docs = await db.documents.find({"user_id": user_id}).to_list(None)
    usage["storage_bytes"] = sum(int(d.get("file_size") or 0) for d in docs)
    return {
        "plan": plan_id,
        "canonical_tier": canonical_tier(plan_id),
        "plan_name": plan["name"],
        "status": sub["status"],
        "features": plan["features"],
        "limits": plan["limits"],
        "usage": usage,
        "trial_ends_at": sub.get("trial_ends_at"),
        "current_period_end": sub.get("current_period_end"),
        "pending_downgrade_plan": sub.get("pending_downgrade_plan"),
    }


async def check_limit(db, user_id, key: str, organization_id=None) -> None:
    """Raise 403 plan_limit_reached when the plan quota is exhausted."""
    from fastapi import HTTPException

    ent = await entitlement(db, user_id, organization_id=organization_id)
    limit = ent["limits"].get(key)
    if limit is not None and ent["usage"].get(key, 0) >= limit:
        raise HTTPException(
            status_code=403,
            detail={
                "error": "plan_limit_reached",
                "limit": key,
                "plan": ent["plan"],
                "message": (
                    f"Your {ent['plan_name']} plan allows {limit} {key}. "
                    "Upgrade to continue — no paid usage was triggered."
                ),
            },
        )


def require_feature(ent: dict, feature: str) -> None:
    from fastapi import HTTPException

    if feature not in ent.get("features", []):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "feature_not_entitled",
                "feature": feature,
                "plan": ent.get("plan"),
                "message": f"Your plan does not include {feature}. Upgrade to unlock.",
            },
        )


async def check_plan_feature(db, user_id, feature_key: str, organization_id=None) -> dict:
    """Check plan entitlement for a Professional/Enterprise feature key.

    Honors an organization's 14-day evaluation window (`org.trial_ends_at`) when
    the subscription is still on untouched default `free`. Once explicitly on
    `starter`, post-trial/cancelled `free`, or `professional`, gates strictly.
    """
    from fastapi import HTTPException

    sub = await get_subscription(db, user_id, organization_id=organization_id)
    eff_plan = _effective_plan(sub)
    in_eval = await _org_in_evaluation_window(db, user_id, sub, organization_id=organization_id)
    eval_plan_id = "enterprise" if in_eval else eff_plan
    plan = get_plan(eval_plan_id)

    if feature_key not in plan.get("features", []):
        raise HTTPException(
            status_code=403,
            detail={
                "error": "feature_not_entitled",
                "feature": feature_key,
                "plan": eff_plan,
                "message": f"Your {get_plan(eff_plan)['name']} plan does not include {feature_key}. Upgrade to unlock.",
            },
        )
    return {
        "plan": eff_plan,
        "effective_plan": eval_plan_id,
        "feature": feature_key,
        "trial_evaluation": in_eval,
        "granted": True,
    }


def require_plan_feature(feature_key: str):
    """FastAPI dependency enforcing SaaS plan gating for a given feature_key."""
    from fastapi import Depends, Request
    from app.auth import get_current_active_user
    from app.database import get_database
    from app.models import User

    async def _dependency(
        request: Request,
        current_user: User = Depends(get_current_active_user),
    ):
        db = await get_database()
        org_id = getattr(getattr(request, "state", None), "organization_id", None)
        return await check_plan_feature(
            db, current_user.id, feature_key, organization_id=org_id
        )

    return _dependency


# ---------------- payment gateway & provider abstractions ----------------

def reject_card_fields(payload: dict) -> None:
    """Reject any raw card/CVV/expiry fields so card info is never accepted or stored."""
    if not isinstance(payload, dict):
        return
    for k, v in payload.items():
        if str(k).strip().lower() in FORBIDDEN_CARD_FIELDS:
            raise ValueError(
                f"Forbidden payment field {k!r}: TaxShield never accepts or stores card/CVV details."
            )
        if isinstance(v, dict):
            reject_card_fields(v)


class PaymentGatewayProvider:
    key = "base"

    def create_order(self, amount_paise: int, currency: str = "INR", meta: Optional[dict] = None) -> dict:
        raise NotImplementedError

    def capture_payment(self, order_id: str, payload: Optional[dict] = None) -> dict:
        raise NotImplementedError

    def refund(self, payment_ref: str, amount_paise: Optional[int] = None, reason: str = "") -> dict:
        raise NotImplementedError


class MockPaymentGateway(PaymentGatewayProvider):
    """Deterministic mock payment gateway for development & automated testing.
    Never processes real charges and strictly rejects card/CVV fields.
    """

    key = "mock_gateway"

    def create_order(
        self,
        amount_paise: int,
        currency: str = "INR",
        meta: Optional[dict] = None,
    ) -> dict:
        reject_card_fields(meta or {})
        if int(amount_paise) < 0:
            raise ValueError("amount_paise must be non-negative")
        return {
            "provider": self.key,
            "order_id": f"MOCK-ORD-{secrets.token_hex(6).upper()}",
            "amount_paise": int(amount_paise),
            "currency": currency,
            "status": "created",
            "mock": True,
        }

    def capture_payment(
        self,
        order_id: str,
        payload: Optional[dict] = None,
    ) -> dict:
        reject_card_fields(payload or {})
        if not order_id:
            raise ValueError("order_id is required")
        return {
            "provider": self.key,
            "order_id": order_id,
            "gateway_txn_ref": f"MOCK-PAY-{secrets.token_hex(6).upper()}",
            "status": "captured",
            "mock": True,
        }

    def refund(
        self,
        payment_ref: str,
        amount_paise: Optional[int] = None,
        reason: str = "",
    ) -> dict:
        return {
            "provider": self.key,
            "gateway_txn_ref": payment_ref,
            "refund_ref": f"MOCK-REF-{secrets.token_hex(6).upper()}",
            "amount_paise": amount_paise,
            "reason": reason,
            "status": "refunded",
            "mock": True,
        }


class BillingProvider:
    key = "manual"

    def checkout(self, sub: dict, plan_id: str) -> dict:
        return {
            "status": "pending_activation",
            "message": (
                "Manual provider: subscription created pending activation. "
                "No charge was made."
            ),
        }

    def cancel(self, sub: dict) -> dict:
        return {"status": "cancelled"}

    def refund(self, sub: dict, reason: str = "") -> dict:
        return {
            "status": "manual_review",
            "message": "Refunds are processed manually. Support will confirm.",
        }


class TestProvider(BillingProvider):
    """Clearly-labelled dev/test adapter. NOT a real payment."""

    key = "test"

    def checkout(self, sub: dict, plan_id: str) -> dict:
        return {
            "status": "test_activated",
            "message": "TEST ADAPTER: no real payment occurred.",
        }


class MockGatewayBillingProvider(BillingProvider):
    """Subscription checkout adapter backed by MockPaymentGateway."""

    key = "mock_gateway"

    def __init__(self):
        self.gateway = MockPaymentGateway()

    def checkout(self, sub: dict, plan_id: str, payload: Optional[dict] = None) -> dict:
        reject_card_fields(payload or {})
        plan = get_plan(plan_id)
        order = self.gateway.create_order(int(plan["price_inr"]), meta={"plan_id": plan_id})
        cap = self.gateway.capture_payment(order["order_id"], payload=payload)
        return {
            "status": "mock_gateway_paid",
            "order_id": order["order_id"],
            "gateway_txn_ref": cap["gateway_txn_ref"],
            "message": "MOCK GATEWAY: deterministic test payment captured (no real charge).",
        }


def provider_for(key: str) -> BillingProvider:
    if key == "test":
        return TestProvider()
    if key == "mock_gateway":
        return MockGatewayBillingProvider()
    return BillingProvider()


# ---------------- GST billing invoice calculation & issuance ----------------

SAAS_SAC_CODE = "998314"
SAAS_GST_RATE_PCT = 18


def compute_billing_gst(
    base_amount_paise: int,
    customer_gstin: str = "",
    taxshield_gstin: Optional[str] = None,
) -> dict:
    """Compute 18% GST (CGST+SGST intra-state or IGST inter-state) in integer paise."""
    base = int(base_amount_paise or 0)
    if base < 0:
        raise ValueError("base_amount_paise must be non-negative")
    ts_gstin = (taxshield_gstin or settings.TAXSHIELD_GSTIN or "29AABCT1234F1Z5").strip().upper()
    cust_gstin = (customer_gstin or "").strip().upper()

    inter_state = (
        len(cust_gstin) >= 2
        and cust_gstin[:2].isdigit()
        and len(ts_gstin) >= 2
        and ts_gstin[:2].isdigit()
        and cust_gstin[:2] != ts_gstin[:2]
    )
    total_gst = round(base * SAAS_GST_RATE_PCT / 100)
    if inter_state:
        cgst = 0
        sgst = 0
        igst = total_gst
    else:
        cgst = total_gst // 2
        sgst = total_gst - cgst
        igst = 0

    return {
        "sac_code": SAAS_SAC_CODE,
        "base_amount_paise": base,
        "cgst_paise": cgst,
        "sgst_paise": sgst,
        "igst_paise": igst,
        "total_paise": base + cgst + sgst + igst,
        "taxshield_gstin": ts_gstin,
        "customer_gstin": cust_gstin,
        "inter_state": inter_state,
    }


async def issue_billing_invoice(
    db,
    user_id,
    organization_id,
    plan_id: str,
    billing_cycle: str = "monthly",
    base_amount_paise: Optional[int] = None,
    customer_gstin: str = "",
    provider: str = "mock_gateway",
    gateway_txn_ref: str = "",
    status: str = "PAID",
) -> dict:
    """Issue a sequential GST billing invoice into `db.billing_invoices`."""
    plan = get_plan(plan_id)
    if base_amount_paise is None:
        base_amount_paise = int(plan["price_inr"])
        if billing_cycle == "annual":
            base_amount_paise = base_amount_paise * 12

    fy = current_fy()
    counter = await db.counters.find_one_and_update(
        {
            "firm_id": "taxshield_platform",
            "scope_id": "billing",
            "prefix": "TS-INV",
            "fy": fy,
        },
        {"$inc": {"seq": 1}, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
        upsert=True,
        return_document=True,
    )
    seq = int((counter or {}).get("seq", 1))
    invoice_number = f"TS-INV-{fy}-{seq:04d}"

    gst = compute_billing_gst(base_amount_paise, customer_gstin=customer_gstin)
    doc = {
        "organization_id": organization_id,
        "user_id": user_id,
        "invoice_number": invoice_number,
        "plan_id": normalize_plan_id(plan_id),
        "billing_cycle": billing_cycle,
        "base_amount_paise": gst["base_amount_paise"],
        "cgst_paise": gst["cgst_paise"],
        "sgst_paise": gst["sgst_paise"],
        "igst_paise": gst["igst_paise"],
        "total_paise": gst["total_paise"],
        "sac_code": gst["sac_code"],
        "taxshield_gstin": gst["taxshield_gstin"],
        "customer_gstin": gst["customer_gstin"],
        "inter_state": gst["inter_state"],
        "provider": provider,
        "gateway_txn_ref": gateway_txn_ref,
        "status": status,
        "issued_at": datetime.now(timezone.utc),
    }
    res = await db.billing_invoices.insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc


# ---------------- password reset tokens ----------------

def new_reset_token() -> tuple[str, str, datetime]:
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode()).hexdigest()
    return raw, digest, datetime.utcnow() + timedelta(minutes=30)


# ---------------- notifications ----------------

NOTIF_CATEGORIES = {
    "security",
    "billing",
    "compliance",
    "tax",
    "invoice",
    "payment",
    "document",
    "ca_review",
    "system",
}


async def notify(
    db,
    user_id,
    title: str,
    body: str = "",
    category: str = "system",
    severity: str = "info",
    link: str | None = None,
) -> None:
    if category not in NOTIF_CATEGORIES:
        category = "system"
    try:
        await db.notifications.insert_one(
            {
                "user_id": user_id,
                "title": title[:200],
                "body": (body or "")[:1000],
                "category": category,
                "severity": severity,
                "link": link,
                "read": False,
                "created_at": datetime.utcnow(),
            }
        )
    except Exception:
        pass


# ---------------- email abstraction (no paid delivery) ----------------

class EmailProvider:
    """Dev/log provider: renders templates, records to audit + in-app notice.
    Real delivery needs operator configuration; the app never depends on it."""

    key = "devlog"

    def send(self, to: str, template: str, context: dict | None = None) -> dict:
        subjects = {
            "welcome": "Welcome to TaxShield",
            "password_reset": "Reset your TaxShield password",
            "invoice": "Your TaxShield invoice",
            "payment_failed": "Payment issue on your TaxShield subscription",
            "trial_expiry": "Your TaxShield trial ends soon",
            "security_alert": "Security alert for your TaxShield account",
            "doc_request": "A CA requested documents",
            "deletion": "Your TaxShield deletion request",
        }
        return {
            "queued": True,
            "provider": self.key,
            "to": to,
            "template": template,
            "subject": subjects.get(template, "TaxShield notification"),
            "delivered": False,
            "note": "No email transport configured: recorded in-app only.",
        }


# ---------------- retention & deletion ----------------

RETENTION = {
    "transactions": "financial",
    "investments": "financial",
    "deductions": "financial",
    "documents": "financial",
    "invoices": "financial",
    "journals": "financial",
    "accounts": "financial",
    "tax_payments": "tax",
    "ais_records": "tax",
    "form26as_records": "tax",
    "tds_records": "tax",
    "audit_events": "security_12m",
    "chat_messages": "operational_12m",
    "notifications": "operational_12m",
    "support_tickets": "support_24m",
    "subscriptions": "billing_7y",
    "billing_invoices": "billing_7y",
    "clients": "operational",
    "tasks": "operational",
}

PURGE_COLLECTIONS = [
    "transactions",
    "investments",
    "deductions",
    "documents",
    "invoices",
    "journals",
    "accounts",
    "parties",
    "products",
    "stock_moves",
    "clients",
    "tasks",
    "doc_requests",
    "reviews",
    "doc_links",
    "chat_messages",
    "notifications",
    "scenarios",
    "obligations",
    "deadlines",
    "tax_payments",
    "ais_records",
    "form26as_records",
    "tds_records",
    "support_tickets",
    "consents",
    "counters",
]
RETAINED_WITH_REASON = {
    "audit_events": "security/compliance retention",
    "subscriptions": "billing records (7y)",
    "billing_invoices": "tax & billing statutory retention (7y)",
    "tax_rules": "regulatory evidence (never deleted)",
}


def manifest_hmac(secret: str, manifest: dict) -> str:
    canonical = __import__("json").dumps(manifest, sort_keys=True, default=str)
    return hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
