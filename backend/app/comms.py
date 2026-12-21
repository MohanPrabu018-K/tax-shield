"""Client Communication & Notification Engine (Phase 7).

Free-first provider abstraction with deterministic mock delivery providers
(`MockEmailProvider`, `MockWhatsAppProvider`), reusable templates across all
five practice reminder categories, consent/opt-out enforcement backed by
`db.communication_preferences`, delivery logs in `db.communication_logs`, retry
handling, and integration with `app.notices.get_upcoming_notice_reminders`.

Zero external network calls are made by mock providers.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import re
from typing import Any, Optional

from bson import ObjectId

from app.config import settings
from app.notices import get_upcoming_notice_reminders


CHANNELS: tuple[str, ...] = ("email", "whatsapp")
ALL_OPT_OUT_CHANNELS: tuple[str, ...] = ("email", "whatsapp", "in_app")
LOG_STATUSES: tuple[str, ...] = (
    "QUEUED",
    "SENT_MOCK",
    "DELIVERED_MOCK",
    "FAILED",
    "OPTED_OUT",
    "RETRYING",
)

MOCK_MODE_BANNER = (
    "Development/Test Mode — Mock Email & WhatsApp Providers Active "
    "(Zero External Messages Sent)"
)

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


# ---------------------------------------------------------------------------
# Provider Abstraction & Mock Providers
# ---------------------------------------------------------------------------

@dataclass
class DeliveryResult:
    channel: str
    provider: str
    recipient: str
    status: str
    provider_message_id: Optional[str] = None
    mock: bool = True
    error_message: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)


class NotificationChannelProvider(ABC):
    channel: str = ""
    key: str = ""

    @abstractmethod
    def validate_recipient(self, recipient: str) -> str:
        """Validate and normalize recipient address/number or raise ValueError."""

    @abstractmethod
    def send(
        self,
        recipient: str,
        subject: str,
        body: str,
        meta: Optional[dict[str, Any]] = None,
    ) -> DeliveryResult:
        """Deliver (or deterministically simulate delivery of) a message."""


def _deterministic_msg_id(prefix: str, recipient: str, subject: str, body: str) -> str:
    digest = hashlib.sha256(f"{recipient}|{subject}|{body}".encode("utf-8")).hexdigest()[:12].upper()
    return f"{prefix}-{digest}"


class MockEmailProvider(NotificationChannelProvider):
    """Deterministic mock email provider (zero external network calls).

    Recipients whose local-part starts with `fail+` deterministically simulate
    delivery failure (`FAILED`) for retry workflow testing.
    """

    channel = "email"
    key = "mock_email"

    def validate_recipient(self, recipient: str) -> str:
        raw = str(recipient or "").strip().lower()
        if not raw or not _EMAIL_RE.match(raw):
            raise ValueError(f"Invalid email recipient '{recipient}'")
        return raw

    def send(
        self,
        recipient: str,
        subject: str,
        body: str,
        meta: Optional[dict[str, Any]] = None,
    ) -> DeliveryResult:
        normalized = self.validate_recipient(recipient)
        local_part = normalized.split("@", 1)[0]
        if local_part.startswith("fail+"):
            return DeliveryResult(
                channel=self.channel,
                provider=self.key,
                recipient=normalized,
                status="FAILED",
                provider_message_id=None,
                mock=True,
                error_message="Simulated mock email failure for 'fail+' test recipient",
                meta={"simulated_failure": True, **(meta or {})},
            )
        msg_id = _deterministic_msg_id("MOCK-EMAIL", normalized, subject, body)
        return DeliveryResult(
            channel=self.channel,
            provider=self.key,
            recipient=normalized,
            status="SENT_MOCK",
            provider_message_id=msg_id,
            mock=True,
            error_message=None,
            meta={"zero_external_calls": True, **(meta or {})},
        )


class MockWhatsAppProvider(NotificationChannelProvider):
    """Deterministic mock WhatsApp provider (zero external network calls).

    Accepts `whatsapp:+919820011223`, `+919820011223`, or 10-digit Indian numbers.
    Deterministically simulates `FAILED` for `whatsapp:+910000000000` (or `fail+` prefix).
    """

    channel = "whatsapp"
    key = "mock_whatsapp"

    def validate_recipient(self, recipient: str) -> str:
        raw = str(recipient or "").strip()
        if not raw:
            raise ValueError("WhatsApp recipient is required")
        cleaned = re.sub(r"[\s\-()]", "", raw)
        if cleaned.lower().startswith("whatsapp:"):
            cleaned = cleaned[len("whatsapp:"):]

        is_fail_prefix = False
        if cleaned.lower().startswith("fail+"):
            is_fail_prefix = True
            cleaned = cleaned[len("fail+"):]

        digits = cleaned[1:] if cleaned.startswith("+") else cleaned
        if not digits.isdigit():
            raise ValueError(f"Invalid WhatsApp recipient '{recipient}'")
        if len(digits) == 10 and not cleaned.startswith("+"):
            digits = f"91{digits}"
        if not (10 <= len(digits) <= 15):
            raise ValueError(f"Invalid WhatsApp phone length for '{recipient}'")

        prefix = "fail+" if is_fail_prefix else ""
        return f"whatsapp:{prefix}+{digits}"

    def send(
        self,
        recipient: str,
        subject: str,
        body: str,
        meta: Optional[dict[str, Any]] = None,
    ) -> DeliveryResult:
        normalized = self.validate_recipient(recipient)
        number_part = normalized.split(":", 1)[1]
        if (
            number_part.startswith("fail+")
            or normalized in ("whatsapp:+910000000000", "whatsapp:+0000000000")
            or number_part.endswith("0000000000")
        ):
            return DeliveryResult(
                channel=self.channel,
                provider=self.key,
                recipient=normalized,
                status="FAILED",
                provider_message_id=None,
                mock=True,
                error_message="Simulated mock WhatsApp failure for test failure number",
                meta={"simulated_failure": True, **(meta or {})},
            )
        msg_id = _deterministic_msg_id("MOCK-WA", normalized, subject, body)
        return DeliveryResult(
            channel=self.channel,
            provider=self.key,
            recipient=normalized,
            status="SENT_MOCK",
            provider_message_id=msg_id,
            mock=True,
            error_message=None,
            meta={"zero_external_calls": True, **(meta or {})},
        )


def provider_for_channel(channel: str) -> NotificationChannelProvider:
    norm = normalize_channel(channel)
    if norm == "email":
        # Configurable via DEFAULT_EMAIL_PROVIDER; free-first mock default
        _ = settings.DEFAULT_EMAIL_PROVIDER
        return MockEmailProvider()
    _ = settings.DEFAULT_WHATSAPP_PROVIDER
    return MockWhatsAppProvider()


def normalize_channel(channel: Optional[str]) -> str:
    norm = str(channel or "").strip().lower()
    if norm not in CHANNELS:
        raise ValueError(f"Unsupported communication channel '{channel}'. Must be one of: {', '.join(CHANNELS)}")
    return norm


# ---------------------------------------------------------------------------
# Reusable Reminder Templates (All 5 Categories)
# ---------------------------------------------------------------------------

class _SafeContext(dict):
    def __missing__(self, key: str) -> str:
        return f"[{key}]"


TEMPLATES: dict[str, dict[str, Any]] = {
    "DOC_REQUEST_REMINDER": {
        "key": "DOC_REQUEST_REMINDER",
        "category": "documents",
        "name": "Document Request Reminder",
        "description": "Remind client to upload pending supporting documents for filing or audit.",
        "supported_channels": ["email", "whatsapp"],
        "required_vars": ["client_name", "document_list", "due_date"],
        "default_vars": {
            "client_name": "Valued Client",
            "document_list": "requested financial & tax documents",
            "due_date": "upcoming deadline",
            "firm_name": "TaxShield Practice",
        },
        "email_subject": "Document Request Reminder: {document_list} due by {due_date}",
        "email_body": (
            "Dear {client_name},\n\n"
            "This is a friendly reminder from {firm_name} to share the following pending documents: "
            "{document_list}.\n"
            "Target submission date: {due_date}.\n\n"
            "Please upload the files via your TaxShield Client Portal or reply to your engagement manager."
        ),
        "whatsapp_body": (
            "Hi {client_name}, reminder from {firm_name}: please upload {document_list} "
            "on your Client Portal by {due_date}."
        ),
    },
    "COMPLIANCE_DEADLINE_REMINDER": {
        "key": "COMPLIANCE_DEADLINE_REMINDER",
        "category": "compliance",
        "name": "Compliance Deadline Reminder",
        "description": "Notify client of upcoming statutory GST, TDS, ITR, Advance Tax, or ROC due dates.",
        "supported_channels": ["email", "whatsapp"],
        "required_vars": ["client_name", "compliance_type", "tax_period", "due_date"],
        "default_vars": {
            "client_name": "Valued Client",
            "compliance_type": "Statutory Compliance",
            "tax_period": "Current Period",
            "due_date": "upcoming statutory date",
            "firm_name": "TaxShield Practice",
        },
        "email_subject": "Compliance Deadline Alert: {compliance_type} ({tax_period}) due {due_date}",
        "email_body": (
            "Dear {client_name},\n\n"
            "Your statutory compliance item '{compliance_type}' for period {tax_period} "
            "is due on {due_date}.\n"
            "Please ensure underlying reconciliations and approvals are completed in time.\n\n"
            "Regards,\n{firm_name}"
        ),
        "whatsapp_body": (
            "Reminder ({firm_name}): {compliance_type} for {tax_period} is due on {due_date} "
            "for {client_name}."
        ),
    },
    "PAYMENT_DUE_REMINDER": {
        "key": "PAYMENT_DUE_REMINDER",
        "category": "payments",
        "name": "Payment Due Reminder",
        "description": "Follow up on pending professional fee invoices or statutory tax challan payments.",
        "supported_channels": ["email", "whatsapp"],
        "required_vars": ["client_name", "invoice_number", "amount_due", "due_date"],
        "default_vars": {
            "client_name": "Valued Client",
            "invoice_number": "Pending Invoice",
            "amount_due": "balance due",
            "due_date": "upon receipt",
            "firm_name": "TaxShield Practice",
        },
        "email_subject": "Payment Reminder: {invoice_number} (Amount: {amount_due})",
        "email_body": (
            "Dear {client_name},\n\n"
            "This is a reminder regarding invoice/challan {invoice_number} for {amount_due}, "
            "due on {due_date}.\n"
            "Kindly share payment confirmation once settled.\n\n"
            "Regards,\n{firm_name}"
        ),
        "whatsapp_body": (
            "Hi {client_name}, payment reminder from {firm_name}: {invoice_number} for {amount_due} "
            "is due on {due_date}."
        ),
    },
    "TASK_FOLLOWUP_REMINDER": {
        "key": "TASK_FOLLOWUP_REMINDER",
        "category": "tasks",
        "name": "Task Follow-up Reminder",
        "description": "Follow up on pending client inputs or confirmation for an active practice task.",
        "supported_channels": ["email", "whatsapp"],
        "required_vars": ["client_name", "task_title", "due_date"],
        "default_vars": {
            "client_name": "Valued Client",
            "task_title": "Pending Engagement Task",
            "due_date": "as soon as possible",
            "firm_name": "TaxShield Practice",
        },
        "email_subject": "Action Required: Follow-up on '{task_title}'",
        "email_body": (
            "Dear {client_name},\n\n"
            "We are following up on '{task_title}' (target date: {due_date}). "
            "Please share your inputs or review comments so our team can proceed.\n\n"
            "Regards,\n{firm_name}"
        ),
        "whatsapp_body": (
            "Hi {client_name}, quick follow-up from {firm_name} regarding '{task_title}' "
            "(due {due_date})."
        ),
    },
    "NOTICE_DEADLINE_REMINDER": {
        "key": "NOTICE_DEADLINE_REMINDER",
        "category": "notices",
        "name": "Notice & Hearing Deadline Reminder",
        "description": "Alert on upcoming or overdue statutory notice reply deadlines and scheduled hearings.",
        "supported_channels": ["email", "whatsapp"],
        "required_vars": ["client_name", "reference_number", "domain", "due_date"],
        "default_vars": {
            "client_name": "Valued Client",
            "reference_number": "Statutory Notice",
            "domain": "TAX",
            "section": "",
            "issuing_authority": "Statutory Authority",
            "reminder_type": "UPCOMING_REPLY_DEADLINE",
            "due_date": "upcoming deadline",
            "days_remaining": "soon",
            "firm_name": "TaxShield Practice",
        },
        "email_subject": "Urgent Notice Reminder [{domain}]: {reference_number} due {due_date}",
        "email_body": (
            "Dear {client_name},\n\n"
            "Notice Reference: {reference_number} ({domain} {section}) issued by {issuing_authority}.\n"
            "Reminder Type: {reminder_type} | Target Date: {due_date} (Days remaining: {days_remaining}).\n\n"
            "Please review the draft response and supporting evidence with your CA team.\n\n"
            "Regards,\n{firm_name}"
        ),
        "whatsapp_body": (
            "Notice Alert ({firm_name}): {domain} notice {reference_number} for {client_name} "
            "has {reminder_type} on {due_date} (days: {days_remaining})."
        ),
    },
}


def list_templates() -> list[dict[str, Any]]:
    return [dict(tpl) for tpl in TEMPLATES.values()]


def render_template(
    template_key: str,
    channel: str,
    context: Optional[dict[str, Any]] = None,
) -> tuple[str, str]:
    key = str(template_key or "").strip().upper()
    if key not in TEMPLATES:
        raise ValueError(
            f"Unknown template '{template_key}'. Available templates: {', '.join(TEMPLATES.keys())}"
        )
    norm_channel = normalize_channel(channel)
    tpl = TEMPLATES[key]
    merged = dict(tpl.get("default_vars") or {})
    if context:
        for k, v in context.items():
            if v is not None and str(v).strip() != "":
                merged[k] = v
    safe = _SafeContext(merged)
    subject = str(tpl["email_subject"]).format_map(safe)
    if norm_channel == "whatsapp":
        body = str(tpl["whatsapp_body"]).format_map(safe)
    else:
        body = str(tpl["email_body"]).format_map(safe)
    return subject, body


# ---------------------------------------------------------------------------
# Consent & Opt-Out Management (`db.communication_preferences`)
# ---------------------------------------------------------------------------

def _org_filter(organization_id: Any) -> dict[str, Any]:
    raw_str = str(organization_id)
    vals: list[Any] = [raw_str]
    if ObjectId.is_valid(raw_str):
        vals.append(ObjectId(raw_str))
    return {"$in": vals}


def default_preferences(organization_id: Any, client_id: str) -> dict[str, Any]:
    return {
        "organization_id": str(organization_id),
        "client_id": str(client_id),
        "email_opt_in": True,
        "whatsapp_opt_in": True,
        "opted_out_channels": [],
        "updated_by": None,
        "updated_at": None,
    }


async def get_communication_preferences(db, organization_id: Any, client_id: str) -> dict[str, Any]:
    doc = await db.communication_preferences.find_one(
        {"organization_id": _org_filter(organization_id), "client_id": str(client_id)}
    )
    if not doc:
        return default_preferences(organization_id, client_id)
    return serialize_comms_doc(doc)


def is_channel_opted_out(prefs: dict[str, Any], channel: str) -> bool:
    norm = normalize_channel(channel)
    opted_out = {str(c).strip().lower() for c in (prefs.get("opted_out_channels") or [])}
    if norm in opted_out:
        return True
    if norm == "email" and not bool(prefs.get("email_opt_in", True)):
        return True
    if norm == "whatsapp" and not bool(prefs.get("whatsapp_opt_in", True)):
        return True
    return False


async def update_communication_preferences(
    db,
    *,
    organization_id: Any,
    client_id: str,
    user_id: Any,
    email_opt_in: Optional[bool] = None,
    whatsapp_opt_in: Optional[bool] = None,
    opted_out_channels: Optional[list[str]] = None,
) -> dict[str, Any]:
    existing = await db.communication_preferences.find_one(
        {"organization_id": _org_filter(organization_id), "client_id": str(client_id)}
    )

    eff_email = bool(existing.get("email_opt_in", True)) if existing else True
    eff_wa = bool(existing.get("whatsapp_opt_in", True)) if existing else True
    eff_opted_out: set[str] = {
        str(c).strip().lower() for c in ((existing or {}).get("opted_out_channels") or [])
    }

    if opted_out_channels is not None:
        if not isinstance(opted_out_channels, list):
            raise ValueError("opted_out_channels must be a list")
        cleaned: set[str] = set()
        for ch in opted_out_channels:
            c = str(ch).strip().lower()
            if c not in ALL_OPT_OUT_CHANNELS:
                raise ValueError(
                    f"Unsupported opt-out channel '{ch}'. Allowed: {', '.join(ALL_OPT_OUT_CHANNELS)}"
                )
            cleaned.add(c)
        eff_opted_out = cleaned
        if email_opt_in is None:
            eff_email = "email" not in eff_opted_out
        if whatsapp_opt_in is None:
            eff_wa = "whatsapp" not in eff_opted_out

    if email_opt_in is not None:
        eff_email = bool(email_opt_in)
        if not eff_email:
            eff_opted_out.add("email")
        else:
            eff_opted_out.discard("email")

    if whatsapp_opt_in is not None:
        eff_wa = bool(whatsapp_opt_in)
        if not eff_wa:
            eff_opted_out.add("whatsapp")
        else:
            eff_opted_out.discard("whatsapp")

    now = datetime.now(timezone.utc)
    update_doc = {
        "organization_id": organization_id,
        "client_id": str(client_id),
        "user_id": user_id,
        "email_opt_in": eff_email,
        "whatsapp_opt_in": eff_wa,
        "opted_out_channels": sorted(eff_opted_out),
        "updated_by": user_id,
        "updated_at": now,
    }
    if existing:
        await db.communication_preferences.update_one(
            {"_id": existing["_id"]},
            {"$set": update_doc},
        )
        saved = await db.communication_preferences.find_one({"_id": existing["_id"]})
    else:
        update_doc["created_at"] = now
        res = await db.communication_preferences.insert_one(update_doc)
        update_doc["_id"] = res.inserted_id
        saved = update_doc

    return serialize_comms_doc(saved)


# ---------------------------------------------------------------------------
# Send, Retry & Notice Reminder Dispatch
# ---------------------------------------------------------------------------

def serialize_comms_doc(doc: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(doc, dict):
        return doc
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if isinstance(v, ObjectId):
            out[k] = str(v)
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, dict):
            out[k] = serialize_comms_doc(v)
        elif isinstance(v, list):
            out[k] = [
                serialize_comms_doc(x) if isinstance(x, dict) else (str(x) if isinstance(x, ObjectId) else x)
                for x in v
            ]
        else:
            out[k] = v
    if "_id" in doc:
        out["id"] = str(doc["_id"])
    return out


async def send_communication(
    db,
    *,
    organization_id: Any,
    client_id: str,
    client_name: str = "",
    user_id: Any,
    channel: str,
    recipient: str,
    template_key: Optional[str] = None,
    subject: Optional[str] = None,
    body: Optional[str] = None,
    context: Optional[dict[str, Any]] = None,
    related_entity: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Validate, check consent/opt-out, invoke mock provider, and log result."""
    norm_channel = normalize_channel(channel)
    provider = provider_for_channel(norm_channel)
    normalized_recipient = provider.validate_recipient(recipient)

    ctx_payload = dict(context or {})
    if client_name and not ctx_payload.get("client_name"):
        ctx_payload["client_name"] = client_name

    eff_template_key = str(template_key).strip().upper() if template_key else None
    if eff_template_key:
        tpl_subject, tpl_body = render_template(eff_template_key, norm_channel, ctx_payload)
        final_subject = str(subject).strip() if subject and str(subject).strip() else tpl_subject
        final_body = str(body).strip() if body and str(body).strip() else tpl_body
    else:
        final_body = str(body or "").strip()
        if not final_body:
            raise ValueError("Either template_key or non-empty message body is required")
        final_subject = str(subject or "").strip() or "Practice Notification"

    prefs = await get_communication_preferences(db, organization_id, str(client_id))
    opted_out = is_channel_opted_out(prefs, norm_channel)

    now = datetime.now(timezone.utc)
    if opted_out:
        log_doc: dict[str, Any] = {
            "organization_id": organization_id,
            "client_id": str(client_id),
            "client_name": client_name,
            "user_id": user_id,
            "channel": norm_channel,
            "provider": provider.key,
            "template_key": eff_template_key,
            "recipient": normalized_recipient,
            "subject": final_subject,
            "body_preview": final_body[:280],
            "body": final_body,
            "status": "OPTED_OUT",
            "attempts": 0,
            "consent_verified": False,
            "provider_message_id": None,
            "error_message": f"Client has opted out of {norm_channel} communications.",
            "related_entity": related_entity or {},
            "mock": True,
            "created_at": now,
            "updated_at": now,
        }
    else:
        result = provider.send(
            normalized_recipient,
            final_subject,
            final_body,
            meta={"client_id": str(client_id), "template_key": eff_template_key},
        )
        log_doc = {
            "organization_id": organization_id,
            "client_id": str(client_id),
            "client_name": client_name,
            "user_id": user_id,
            "channel": norm_channel,
            "provider": result.provider,
            "template_key": eff_template_key,
            "recipient": result.recipient,
            "subject": final_subject,
            "body_preview": final_body[:280],
            "body": final_body,
            "status": result.status,
            "attempts": 1,
            "consent_verified": True,
            "provider_message_id": result.provider_message_id,
            "error_message": result.error_message,
            "related_entity": related_entity or {},
            "mock": True,
            "created_at": now,
            "updated_at": now,
        }

    res = await db.communication_logs.insert_one(log_doc)
    log_doc["_id"] = res.inserted_id
    return serialize_comms_doc(log_doc)


async def retry_communication(
    db,
    *,
    organization_id: Any,
    log_doc: dict[str, Any],
    user_id: Any,
    override_recipient: Optional[str] = None,
) -> dict[str, Any]:
    """Retry a FAILED or RETRYING communication log entry."""
    current_status = str(log_doc.get("status") or "").upper()
    if current_status not in ("FAILED", "RETRYING"):
        raise ValueError(
            f"Only FAILED or RETRYING communications can be retried (current status: {current_status})"
        )

    channel = normalize_channel(log_doc.get("channel"))
    provider = provider_for_channel(channel)
    target_recipient = override_recipient if override_recipient is not None else log_doc.get("recipient")
    normalized_recipient = provider.validate_recipient(str(target_recipient or ""))

    client_id = str(log_doc.get("client_id") or "")
    prefs = await get_communication_preferences(db, organization_id, client_id)
    now = datetime.now(timezone.utc)
    attempts = int(log_doc.get("attempts") or 0) + 1

    if is_channel_opted_out(prefs, channel):
        updates = {
            "recipient": normalized_recipient,
            "status": "OPTED_OUT",
            "consent_verified": False,
            "attempts": attempts,
            "error_message": f"Client has opted out of {channel} communications.",
            "user_id": user_id,
            "updated_at": now,
        }
    else:
        subject = log_doc.get("subject") or "Practice Notification"
        body = log_doc.get("body") or log_doc.get("body_preview") or ""
        result = provider.send(
            normalized_recipient,
            subject,
            body,
            meta={"retry": True, "attempt": attempts},
        )
        updates = {
            "recipient": result.recipient,
            "provider": result.provider,
            "status": result.status,
            "attempts": attempts,
            "consent_verified": True,
            "provider_message_id": result.provider_message_id,
            "error_message": result.error_message,
            "user_id": user_id,
            "updated_at": now,
        }

    await db.communication_logs.update_one(
        {"_id": log_doc["_id"], "organization_id": _org_filter(organization_id)},
        {"$set": updates},
    )
    updated = await db.communication_logs.find_one({"_id": log_doc["_id"]})
    return serialize_comms_doc(updated)


async def dispatch_notice_reminders(
    db,
    *,
    organization_id: Any,
    user_id: Any,
    within_days: int = 7,
    channel: str = "email",
    client_id: Optional[str] = None,
    allowed_client_ids: Optional[set[str]] = None,
) -> dict[str, Any]:
    """Query `notices.get_upcoming_notice_reminders` and dispatch mock reminders."""
    norm_channel = normalize_channel(channel)
    reminders = await get_upcoming_notice_reminders(
        db, str(organization_id), within_days=max(0, int(within_days))
    )

    if client_id:
        reminders = [r for r in reminders if str(r.get("client_id")) == str(client_id)]
    if allowed_client_ids is not None:
        reminders = [r for r in reminders if str(r.get("client_id")) in allowed_client_ids]

    dispatched: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    sent_count = 0
    opted_out_count = 0
    failed_count = 0

    for rem in reminders:
        cid = str(rem.get("client_id") or "")
        cname = rem.get("client_name") or "Client"
        raw_recipient = rem.get("client_email") if norm_channel == "email" else rem.get("client_phone")
        if not raw_recipient or not str(raw_recipient).strip():
            skipped.append(
                {
                    "notice_id": rem.get("notice_id"),
                    "client_id": cid,
                    "client_name": cname,
                    "reason": f"missing_{norm_channel}_recipient",
                }
            )
            continue

        try:
            log_entry = await send_communication(
                db,
                organization_id=organization_id,
                client_id=cid,
                client_name=cname,
                user_id=user_id,
                channel=norm_channel,
                recipient=str(raw_recipient),
                template_key="NOTICE_DEADLINE_REMINDER",
                context={
                    "client_name": cname,
                    "reference_number": rem.get("reference_number") or "Notice",
                    "domain": rem.get("domain") or "TAX",
                    "section": rem.get("section") or "",
                    "issuing_authority": rem.get("issuing_authority") or "Authority",
                    "reminder_type": rem.get("reminder_type") or "UPCOMING_REPLY_DEADLINE",
                    "due_date": rem.get("due_date") or "",
                    "days_remaining": rem.get("days_remaining"),
                },
                related_entity={
                    "type": "notice",
                    "id": rem.get("notice_id"),
                    "reference_number": rem.get("reference_number"),
                    "reminder_type": rem.get("reminder_type"),
                },
            )
        except ValueError as exc:
            skipped.append(
                {
                    "notice_id": rem.get("notice_id"),
                    "client_id": cid,
                    "client_name": cname,
                    "reason": str(exc),
                }
            )
            continue

        dispatched.append(log_entry)
        st = log_entry.get("status")
        if st in ("SENT_MOCK", "DELIVERED_MOCK"):
            sent_count += 1
        elif st == "OPTED_OUT":
            opted_out_count += 1
        elif st == "FAILED":
            failed_count += 1

    return {
        "within_days": within_days,
        "channel": norm_channel,
        "total_reminders": len(reminders),
        "dispatched_count": len(dispatched),
        "sent_count": sent_count,
        "opted_out_count": opted_out_count,
        "failed_count": failed_count,
        "skipped_count": len(skipped),
        "logs": dispatched,
        "skipped": skipped,
        "mock_banner": MOCK_MODE_BANNER,
    }
