"""
DevPilot AI - Shared input validation helpers.

Untrusted text is validated on the way in (length, character set) and escaped on the
way out (React and Jinja2 autoescaping). We do not HTML-escape at input time, because
that corrupts data and leads to double-escaping.
"""

import re
import urllib.parse

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def reject_control_chars(value: str) -> str:
    """Reject NUL and other non-printing control characters (tabs/newlines are allowed)."""
    if _CONTROL_CHARS.search(value):
        raise ValueError("Value contains invalid control characters.")
    return value


def clean_single_line(value: str) -> str:
    """Strip surrounding whitespace and reject control characters and line breaks."""
    value = value.strip()
    reject_control_chars(value)
    if "\n" in value or "\r" in value:
        raise ValueError("Value must be a single line.")
    return value


def validate_http_url(value: str) -> str:
    """Accept only absolute http(s) URLs without embedded credentials."""
    value = clean_single_line(value)
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL must be an absolute http:// or https:// URL.")
    if parsed.username or parsed.password:
        raise ValueError("URL must not contain credentials.")
    return value


def validate_target_url(value: str) -> str:
    """http(s) URL whose host is on the server's ALLOWED_TARGET_HOSTS list (SSRF guard)."""
    from ..core.config import settings

    value = validate_http_url(value)
    host = (urllib.parse.urlparse(value).hostname or "").lower()
    allowed = {h.lower() for h in settings.ALLOWED_TARGET_HOSTS}
    if host not in allowed:
        raise ValueError("Target host is not in the server's ALLOWED_TARGET_HOSTS list.")
    return value
