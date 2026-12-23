import re
from datetime import datetime, timezone


def utcnow() -> datetime:
    """Timezone-aware "now". Every timestamp column is timestamptz."""
    return datetime.now(timezone.utc)


def normalize_phone(raw: str | None) -> str:
    """
    Canonical form is "+<digits>".

    Meta's webhooks send numbers without the plus while people type or import
    them with one, plus spaces and dashes. Without a single form the same
    person ends up as two contacts. Returns "" when there are no usable digits.
    """
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    return f"+{digits}" if 7 <= len(digits) <= 15 else ""


def phone_variants(raw: str | None) -> list[str]:
    """Forms a number may be stored under, including rows saved before normalisation."""
    phone = normalize_phone(raw)
    return [phone, phone[1:]] if phone else []
