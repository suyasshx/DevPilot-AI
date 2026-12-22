"""
DevPilot AI - Placeholders inside test cases, filled in when a test is sent.

- {{unique}}, {{unique:2}}: values that differ on every run, so a test that creates a user or
  an order can be rerun without hitting "already exists".
- {{TOKEN}}: the caller's credential. The executor adds it where the contract says it belongs.
- {{INVALID}}: a credential that must be refused.
"""

import re
from typing import Any

UNIQUE = "{{unique}}"
UNIQUE_2 = "{{unique:2}}"
UNIQUE_3 = "{{unique:3}}"
UNIQUE_4 = "{{unique:4}}"
TOKEN = "{{TOKEN}}"
INVALID_CREDENTIAL = "{{INVALID}}"
SAMPLE_NONCE = "0a1b2c3d"  # used when a test is checked but not sent

_UNIQUE = re.compile(r"\{\{unique(?::(\d))?\}\}")


def render(value: Any, nonce: str = SAMPLE_NONCE) -> Any:
    """Copy of a JSON value with its {{unique}} placeholders filled in."""
    if isinstance(value, str):
        return _UNIQUE.sub(lambda m: nonce + (m.group(1) or ""), value)
    if isinstance(value, dict):
        return {k: render(v, nonce) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, nonce) for v in value]
    return value
