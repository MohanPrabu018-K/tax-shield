"""Notice & Litigation Management domain kernel (Phase 2).

Supports Income Tax, GST, TDS, ROC, and Other statutory notices:
- Domain, status, and date validation
- Maker-Checker governance for draft reply approval (actor != preparer)
- Manual-only government portal response recording (never auto-submits)
- Dedicated dashboard metrics (new, upcoming deadlines, overdue, hearings, pending review, closed)
- Reminder query hook (`get_upcoming_notice_reminders`) for M5 Communications
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from typing import Any, Optional

from bson import ObjectId

NOTICE_DOMAINS: tuple[str, ...] = (
    "INCOME_TAX",
    "GST",
    "TDS",
    "ROC",
    "OTHER",
)

NOTICE_STATUSES: tuple[str, ...] = (
    "NEW",
    "UNDER_REVIEW",
    "DRAFT_READY",
    "PENDING_APPROVAL",
    "APPROVED_TO_SUBMIT",
    "SUBMITTED_RECORDED",
    "HEARING_SCHEDULED",
    "CLOSED",
)

PENDING_REVIEW_STATUSES: set[str] = {
    "UNDER_REVIEW",
    "DRAFT_READY",
    "PENDING_APPROVAL",
}

ALLOWED_STATUS_TRANSITIONS: dict[str, set[str]] = {
    "NEW": {"UNDER_REVIEW", "DRAFT_READY", "PENDING_APPROVAL", "HEARING_SCHEDULED", "CLOSED"},
    "UNDER_REVIEW": {"DRAFT_READY", "PENDING_APPROVAL", "HEARING_SCHEDULED", "CLOSED"},
    "DRAFT_READY": {"UNDER_REVIEW", "PENDING_APPROVAL", "HEARING_SCHEDULED", "CLOSED"},
    "PENDING_APPROVAL": {
        "UNDER_REVIEW",
        "DRAFT_READY",
        "APPROVED_TO_SUBMIT",
        "HEARING_SCHEDULED",
        "CLOSED",
    },
    "APPROVED_TO_SUBMIT": {
        "SUBMITTED_RECORDED",
        "HEARING_SCHEDULED",
        "DRAFT_READY",
        "UNDER_REVIEW",
        "CLOSED",
    },
    "SUBMITTED_RECORDED": {"HEARING_SCHEDULED", "CLOSED"},
    "HEARING_SCHEDULED": {
        "UNDER_REVIEW",
        "DRAFT_READY",
        "PENDING_APPROVAL",
        "APPROVED_TO_SUBMIT",
        "SUBMITTED_RECORDED",
        "CLOSED",
    },
    "CLOSED": {"UNDER_REVIEW"},
}

MANUAL_SUBMISSION_DISCLAIMER = (
    "Submission was recorded manually by the practitioner. "
    "TaxShield never auto-submits or files directly on government portals."
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_iso_date(val: Any, label: str = "date") -> Optional[str]:
    """Validate optional YYYY-MM-DD (or ISO datetime prefix) string; return YYYY-MM-DD or None."""
    if val is None:
        return None
    raw = str(val).strip()
    if not raw:
        return None
    candidate = raw[:10]
    if not _DATE_RE.match(candidate):
        raise ValueError(f"Invalid {label} '{val}': expected YYYY-MM-DD format")
    try:
        date.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"Invalid {label} '{val}': {exc}") from exc
    return candidate


def _safe_date(val: Any) -> Optional[date]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except Exception:
        return None


def normalize_domain(domain: Optional[str]) -> str:
    raw = (domain or "").strip().upper().replace(" ", "_").replace("-", "_")
    if raw not in NOTICE_DOMAINS:
        raise ValueError(
            f"Unsupported notice domain '{domain}'. Must be one of: {', '.join(NOTICE_DOMAINS)}"
        )
    return raw


def normalize_status(status: Optional[str]) -> str:
    raw = (status or "").strip().upper().replace(" ", "_").replace("-", "_")
    if raw not in NOTICE_STATUSES:
        raise ValueError(
            f"Unsupported notice status '{status}'. Must be one of: {', '.join(NOTICE_STATUSES)}"
        )
    return raw


def _clean_doc_ids(raw: Any) -> list[str]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("supporting_doc_ids must be a list of document IDs")
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        s = str(item).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def validate_notice_create(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a new notice record."""
    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object")

    client_id = str(payload.get("client_id") or "").strip()
    if not client_id:
        raise ValueError("client_id is required")

    reference_number = str(payload.get("reference_number") or "").strip()
    if not reference_number:
        raise ValueError("reference_number is required")

    issuing_authority = str(payload.get("issuing_authority") or "").strip()
    if not issuing_authority:
        raise ValueError("issuing_authority is required")

    domain = normalize_domain(payload.get("domain") or "OTHER")
    section = str(payload.get("section") or "").strip()
    assessment_year = str(payload.get("assessment_year") or "").strip()
    subject = str(payload.get("subject") or "").strip()

    issue_date = parse_iso_date(payload.get("issue_date"), "issue_date")
    receipt_date = parse_iso_date(payload.get("receipt_date"), "receipt_date")
    reply_deadline = parse_iso_date(payload.get("reply_deadline"), "reply_deadline")
    next_hearing_date = parse_iso_date(payload.get("next_hearing_date"), "next_hearing_date")

    if issue_date and receipt_date and receipt_date < issue_date:
        raise ValueError("receipt_date cannot be earlier than issue_date")

    assigned_to = str(payload.get("assigned_to") or "").strip() or None
    reviewer_id = str(payload.get("reviewer_id") or "").strip() or None
    branch_id = str(payload.get("branch_id") or "").strip() or None

    initial_status = "NEW"
    if payload.get("status"):
        requested = normalize_status(payload.get("status"))
        if requested in ("APPROVED_TO_SUBMIT", "SUBMITTED_RECORDED"):
            raise ValueError(
                f"Cannot create notice directly in '{requested}' status; "
                "draft reply and independent reviewer approval are required first."
            )
        initial_status = requested

    draft_reply = str(payload.get("draft_reply") or "").strip()
    supporting_doc_ids = _clean_doc_ids(payload.get("supporting_doc_ids"))

    now = datetime.now(timezone.utc)
    return {
        "client_id": client_id,
        "branch_id": branch_id,
        "domain": domain,
        "section": section,
        "reference_number": reference_number,
        "issuing_authority": issuing_authority,
        "assessment_year": assessment_year,
        "subject": subject,
        "issue_date": issue_date,
        "receipt_date": receipt_date,
        "reply_deadline": reply_deadline,
        "next_hearing_date": next_hearing_date,
        "assigned_to": assigned_to,
        "reviewer_id": reviewer_id,
        "status": initial_status,
        "draft_reply": draft_reply,
        "draft_version": 1 if draft_reply else 0,
        "draft_author_id": None,
        "draft_author_name": None,
        "draft_updated_at": now if draft_reply else None,
        "approved_by": None,
        "approved_by_name": None,
        "approved_at": None,
        "approval_notes": None,
        "final_response_ref": None,
        "submitted_at": None,
        "submitted_by": None,
        "submission_mode": None,
        "submission_disclaimer": None,
        "supporting_doc_ids": supporting_doc_ids,
        "comments": [],
        "created_at": now,
        "updated_at": now,
    }


def can_transition_status(current_status: str, target_status: str) -> bool:
    if current_status == target_status:
        return True
    allowed = ALLOWED_STATUS_TRANSITIONS.get(current_status, set())
    return target_status in allowed


def is_notice_approved(notice: dict[str, Any]) -> bool:
    """Check whether notice currently holds an active reviewer approval."""
    return bool(notice.get("approved_by") and notice.get("approved_at"))


def serialize_notice(doc: dict[str, Any], client_name: Optional[str] = None) -> dict[str, Any]:
    """Serialize Mongo notice document to JSON-safe dict with explicit manual disclaimer."""
    if not isinstance(doc, dict):
        return doc
    out: dict[str, Any] = {}
    for k, v in doc.items():
        if isinstance(v, ObjectId):
            out[k] = str(v)
        elif isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, list):
            out[k] = [
                serialize_notice(x) if isinstance(x, dict) else (str(x) if isinstance(x, ObjectId) else x)
                for x in v
            ]
        elif isinstance(v, dict):
            out[k] = serialize_notice(v)
        else:
            out[k] = v
    if "_id" in doc:
        out["id"] = str(doc["_id"])
    if client_name is not None and not out.get("client_name"):
        out["client_name"] = client_name
    if out.get("status") == "SUBMITTED_RECORDED":
        out.setdefault("submission_mode", "MANUAL_PRACTITIONER_RECORDED")
        out["submission_disclaimer"] = out.get("submission_disclaimer") or MANUAL_SUBMISSION_DISCLAIMER
    return out


def compute_notice_dashboard(
    notices: list[dict[str, Any]],
    *,
    as_of: Optional[date] = None,
    upcoming_window_days: int = 14,
) -> dict[str, Any]:
    """Compute dedicated Notice & Litigation dashboard buckets deterministically."""
    today = as_of or datetime.now(timezone.utc).date()
    horizon = today + timedelta(days=max(1, int(upcoming_window_days)))

    buckets: dict[str, list[dict[str, Any]]] = {
        "new_notices": [],
        "upcoming_deadlines": [],
        "overdue_replies": [],
        "upcoming_hearings": [],
        "pending_internal_reviews": [],
        "closed_matters": [],
    }

    for n in notices:
        status = (n.get("status") or "NEW").upper()
        if status == "NEW":
            buckets["new_notices"].append(n)
        if status in PENDING_REVIEW_STATUSES:
            buckets["pending_internal_reviews"].append(n)
        if status == "CLOSED":
            buckets["closed_matters"].append(n)

        # Reply deadline tracking (ignore already submitted or closed matters)
        if status not in ("SUBMITTED_RECORDED", "CLOSED"):
            dl = _safe_date(n.get("reply_deadline"))
            if dl is not None:
                if dl < today:
                    buckets["overdue_replies"].append(n)
                elif today <= dl <= horizon:
                    buckets["upcoming_deadlines"].append(n)

        # Hearing tracking (ignore closed matters)
        if status != "CLOSED":
            hr = _safe_date(n.get("next_hearing_date"))
            if hr is not None and hr >= today:
                buckets["upcoming_hearings"].append(n)

    buckets["upcoming_deadlines"].sort(key=lambda x: str(x.get("reply_deadline") or ""))
    buckets["overdue_replies"].sort(key=lambda x: str(x.get("reply_deadline") or ""))
    buckets["upcoming_hearings"].sort(key=lambda x: str(x.get("next_hearing_date") or ""))

    counts = {k: len(v) for k, v in buckets.items()}
    return {
        "as_of": today.isoformat(),
        "upcoming_window_days": upcoming_window_days,
        "total_notices": len(notices),
        "counts": counts,
        "items": buckets,
        "disclaimer": MANUAL_SUBMISSION_DISCLAIMER,
    }


def _org_filter(organization_id: Any) -> dict[str, Any]:
    raw_str = str(organization_id)
    candidates: list[Any] = [raw_str]
    if ObjectId.is_valid(raw_str):
        candidates.append(ObjectId(raw_str))
    return {"organization_id": {"$in": candidates}}


async def get_upcoming_notice_reminders(
    db,
    organization_id: str,
    within_days: int = 7,
    *,
    as_of: Optional[date] = None,
) -> list[dict[str, Any]]:
    """Reminder hook exported for M5 (`comms.py`).

    Returns upcoming & overdue reply deadlines and upcoming hearings within
    `within_days`, enriched with client & notice metadata.
    """
    if db is None or not organization_id:
        return []

    today = as_of or datetime.now(timezone.utc).date()
    horizon = today + timedelta(days=max(0, int(within_days)))

    notices = await db.notices.find(
        {
            **_org_filter(organization_id),
            "status": {"$ne": "CLOSED"},
        }
    ).to_list(None)

    if not notices:
        return []

    client_oids: list[ObjectId] = []
    for n in notices:
        cid = str(n.get("client_id") or "")
        if ObjectId.is_valid(cid):
            client_oids.append(ObjectId(cid))

    clients_map: dict[str, dict[str, Any]] = {}
    if client_oids:
        for c in await db.clients.find({"_id": {"$in": client_oids}}).to_list(None):
            clients_map[str(c["_id"])] = c

    reminders: list[dict[str, Any]] = []
    for n in notices:
        notice_id = str(n.get("_id") or n.get("id") or "")
        cid = str(n.get("client_id") or "")
        client_doc = clients_map.get(cid, {})
        client_name = client_doc.get("name") or n.get("client_name") or "Client"
        client_email = client_doc.get("email") or ""
        client_phone = client_doc.get("phone") or client_doc.get("contact") or ""
        status = (n.get("status") or "NEW").upper()

        base_meta = {
            "notice_id": notice_id,
            "organization_id": str(organization_id),
            "client_id": cid,
            "client_name": client_name,
            "client_email": client_email,
            "client_phone": client_phone,
            "domain": n.get("domain", "OTHER"),
            "section": n.get("section", ""),
            "reference_number": n.get("reference_number", ""),
            "issuing_authority": n.get("issuing_authority", ""),
            "assessment_year": n.get("assessment_year", ""),
            "status": status,
            "reply_deadline": n.get("reply_deadline"),
            "next_hearing_date": n.get("next_hearing_date"),
            "assigned_to": n.get("assigned_to"),
            "reviewer_id": n.get("reviewer_id"),
        }

        if status != "SUBMITTED_RECORDED":
            dl = _safe_date(n.get("reply_deadline"))
            if dl is not None and dl <= horizon:
                days_rem = (dl - today).days
                reminders.append(
                    {
                        **base_meta,
                        "reminder_type": "OVERDUE_REPLY" if days_rem < 0 else "UPCOMING_REPLY_DEADLINE",
                        "due_date": dl.isoformat(),
                        "days_remaining": days_rem,
                        "is_overdue": days_rem < 0,
                    }
                )

        hr = _safe_date(n.get("next_hearing_date"))
        if hr is not None and today <= hr <= horizon:
            days_rem = (hr - today).days
            reminders.append(
                {
                    **base_meta,
                    "reminder_type": "UPCOMING_HEARING",
                    "due_date": hr.isoformat(),
                    "days_remaining": days_rem,
                    "is_overdue": False,
                }
            )

    reminders.sort(key=lambda r: (r.get("due_date") or "", r.get("reminder_type") or ""))
    return reminders
