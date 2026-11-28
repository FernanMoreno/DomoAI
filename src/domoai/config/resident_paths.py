"""The resident consent route space, shared by configuration and management routing."""

from __future__ import annotations

RESIDENT_CONSENT_POSTS = frozenset(
    {
        "/api/v1/resident/session",
        "/api/v1/resident/reviews",
        "/api/v1/resident/decisions",
    }
)
_RECEIPT_PREFIX = "/api/v1/resident/decisions/"


def is_resident_receipt_path(path: str) -> bool:
    """C6 receipt reads: exactly one non-empty segment under the decisions route."""

    rest = path.removeprefix(_RECEIPT_PREFIX)
    return path.startswith(_RECEIPT_PREFIX) and bool(rest) and "/" not in rest
