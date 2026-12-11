"""
DevPilot AI - Small text helpers shared by models and services.
"""

import re


def slugify(text: str) -> str:
    """Create a URL-safe slug from a display name."""
    s = (text or "").lower().strip()
    s = re.sub(r"[^\w\s-]", "", s)
    return re.sub(r"[-\s]+", "-", s).strip("-")
