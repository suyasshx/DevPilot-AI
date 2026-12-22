"""
DevPilot AI - Placeholders inside test cases, filled in when a test is sent.

- {{unique}}, {{unique:2}}: values that differ on every run, so a test that creates a user or
  an order can be rerun without hitting "already exists".
- {{fill:N}}: like {{unique}}, but exactly N characters long.
- {{TOKEN}}: the caller's credential. The executor adds it where the contract says it belongs.
- {{INVALID}}: a credential that must be refused.
"""

import hashlib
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
_FILL = re.compile(r"\{\{fill:(\d{1,5})\}\}")


def _letters(nonce: str, length: int) -> str:
    """`length` letters that depend on the nonce, varied from the first one on."""
    digest = hashlib.sha256(f"{nonce}:{length}".encode()).digest()
    return "".join(chr(97 + b % 26) for b in digest[:length]).ljust(length, "x")


def render(value: Any, nonce: str = SAMPLE_NONCE) -> Any:
    """Copy of a JSON value with its {{unique}} and {{fill}} placeholders filled in."""
    if isinstance(value, str):
        if "{{" not in value:
            return value
        value = _FILL.sub(lambda m: _letters(nonce, int(m.group(1))), value)
        return _UNIQUE.sub(lambda m: nonce + (m.group(1) or ""), value)
    if isinstance(value, dict):
        return {k: render(v, nonce) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, nonce) for v in value]
    return value
