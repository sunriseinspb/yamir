from datetime import datetime, timezone
from typing import Any

class MemoryPlaneError(Exception):
    """Base exception for all memory_plane errors."""

class ValidationError(MemoryPlaneError, ValueError):
    """Raised when input data violates schema or format constraints."""

LIFE_ORIGINS: tuple[str, ...] = (
    "user_fact",
    "system_proposal",
)

APPROVAL_STATUSES: tuple[str, ...] = (
    "pending_review",
    "confirmed",
    "edited",
    "rejected",
)

ACTIVE_APPROVAL_STATUSES: tuple[str, ...] = (
    "confirmed",
    "edited",
)

INVENTORY_STATUSES: tuple[str, ...] = (
    "in_stock",
    "low",
    "empty",
    "missing",
    "unknown",
)

LIFE_SPHERES: tuple[str, ...] = (
    "health",
    "nutrition",
    "sleep",
    "personal_care",
    "wardrobe_and_shoes",
    "home_and_maintenance",
    "rest_and_social",
    "shopping_and_finance",
)

INTAKE_LOG_STATUSES: tuple[str, ...] = (
    "taken",
    "skipped",
    "snoozed",
)

_UTC_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

def validate_non_empty_str(value: Any, field_name: str) -> str:
    """Ensure value is a non-empty string after trimming checks."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} must be a non-empty string")
    return value.strip()

def utc_now_iso() -> str:
    """Return current UTC timestamp in fixed-width lexicographically sortable ISO-8601."""
    return datetime.now(timezone.utc).strftime(_UTC_FORMAT)

def normalize_iso_utc(value: str, field_name: str = "timestamp") -> str:
    """Parse timezone-aware ISO-8601 string and return canonical UTC .%fZ string."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} must be a non-empty ISO-8601 string")
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError(f"{field_name} is not a valid ISO-8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValidationError(f"{field_name} must include an explicit timezone offset or 'Z'")
    return parsed.astimezone(timezone.utc).strftime(_UTC_FORMAT)
