"""Shared API-router helpers (request id, serialization, org filter).

Consolidated from identical per-router copies (_rid / _serialize /
_org_match) that previously lived in every *_api module. Behaviour is
preserved exactly: same conversions, same $in org matching.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from bson import ObjectId
from fastapi import Request


def request_id(request: Request) -> Optional[str]:
    return getattr(getattr(request, "state", None), "request_id", None)


def org_match(organization_id: Any) -> dict[str, Any]:
    raw = str(organization_id)
    vals: list[Any] = [raw]
    if ObjectId.is_valid(raw):
        vals.append(ObjectId(raw))
    return {"$in": vals}


def serialize(doc: Any) -> Any:
    if isinstance(doc, list):
        return [serialize(x) for x in doc]
    if isinstance(doc, dict):
        out: dict[str, Any] = {}
        for k, v in doc.items():
            if isinstance(v, ObjectId):
                v = str(v)
            elif isinstance(v, datetime):
                v = v.isoformat()
            elif isinstance(v, (list, dict)):
                v = serialize(v)
            out[k] = v
        if "_id" in doc and "id" not in out:
            out["id"] = str(doc["_id"])
        return out
    if isinstance(doc, ObjectId):
        return str(doc)
    if isinstance(doc, datetime):
        return doc.isoformat()
    return doc
