"""
DevPilot AI - JSON Schema checks for request and response bodies.

Covers the parts of JSON Schema that OpenAPI 3.0/3.1 contracts use. Written here instead of
using a general validator because specs are uploaded by users: it runs in time linear in the
schema and value, never fetches a $ref, and gives up on regular expressions that take too long.
Each problem names the rule it broke, which contract coverage relies on.
"""

import ipaddress
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import regex

PATTERN_TIMEOUT_SECONDS = 0.05
MAX_PATTERN_LENGTH = 500
MAX_PATTERN_INPUT = 10_000


@dataclass(frozen=True)
class Violation:
    """One place where a value breaks its schema."""

    path: str      # e.g. "body.items[0].price"
    keyword: str   # e.g. "type", "minimum", "required"
    message: str   # human readable, without the path
    field: str = ""  # for "required": the missing field

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


def matches_pattern(value: str, pattern: Any) -> Optional[bool]:
    """Whether `value` matches, or None when the pattern can't be checked safely."""
    if not isinstance(pattern, str) or len(pattern) > MAX_PATTERN_LENGTH or len(value) > MAX_PATTERN_INPUT:
        return None
    try:
        return regex.search(pattern, value, timeout=PATTERN_TIMEOUT_SECONDS) is not None
    except (regex.error, TimeoutError, RecursionError, MemoryError, OverflowError):
        return None


def _is_email(v: str) -> bool:
    local, _, domain = v.partition("@")
    return bool(local and "." in domain and "@" not in domain and not any(c.isspace() for c in v)
                and all(domain.split(".")))


def _is_datetime(v: str) -> bool:
    if len(v) < 19 or v[10] not in "Tt ":
        return False
    datetime.fromisoformat(v.replace("Z", "+00:00").replace("z", "+00:00"))
    return True


_FORMATS = {
    "email": _is_email,
    "uuid": lambda v: len(v) == 36 and bool(uuid.UUID(v)),
    "date": lambda v: len(v) == 10 and bool(date.fromisoformat(v)),
    "date-time": _is_datetime,
    "ipv4": lambda v: bool(ipaddress.IPv4Address(v)),
    "ipv6": lambda v: bool(ipaddress.IPv6Address(v)),
    "uri": lambda v: bool(urlparse(v).scheme),
}
CHECKED_FORMATS = frozenset(_FORMATS)


def matches_format(value: str, fmt: Any) -> Optional[bool]:
    """Whether `value` has the named format, or None for formats that aren't checked."""
    check = _FORMATS.get(fmt) if isinstance(fmt, str) else None
    if check is None:
        return None
    try:
        return bool(check(value))
    except ValueError:
        return False


def matches_type(v: Any, kind: Any) -> bool:
    """JSON Schema type check (bool is not an integer/number; unknown types are permissive)."""
    return {
        "null": v is None,
        "object": isinstance(v, dict),
        "array": isinstance(v, list),
        "string": isinstance(v, str),
        # JSON doesn't distinguish 1 from 1.0, and JSON Schema counts both as integers.
        "integer": (isinstance(v, int) or (isinstance(v, float) and v.is_integer())) and not isinstance(v, bool),
        "number": isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": isinstance(v, bool),
    }.get(kind, True) if isinstance(kind, str) else True


def is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def limits(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Numeric limits as {keyword: bound}, reading both the 3.0 and 3.1 spelling of exclusive ones."""
    out: Dict[str, Any] = {}
    for key, exclusive in (("minimum", "exclusiveMinimum"), ("maximum", "exclusiveMaximum")):
        bound, ex = schema.get(key), schema.get(exclusive)
        if ex is True and is_number(bound):
            out[exclusive] = bound
        else:
            if is_number(bound):
                out[key] = bound
            if is_number(ex):
                out[exclusive] = ex
    return out


def _short(v: Any) -> str:
    return repr(str(v)[:40])


def find_violations(value: Any, schema: Any, where: str = "body", limit: int = 5) -> List[Violation]:
    """Up to `limit` places where a JSON value does not match a (dereferenced) schema."""
    problems: List[Violation] = []

    def add(at: str, keyword: str, message: str, field: str = "") -> None:
        if len(problems) < limit:
            problems.append(Violation(at, keyword, message, field))

    def check_number(v: Any, s: Dict[str, Any], at: str) -> None:
        for keyword, bound in limits(s).items():
            if keyword == "minimum" and v < bound:
                add(at, keyword, f"must be at least {bound}, got {v}")
            elif keyword == "maximum" and v > bound:
                add(at, keyword, f"must be at most {bound}, got {v}")
            elif keyword == "exclusiveMinimum" and v <= bound:
                add(at, keyword, f"must be more than {bound}, got {v}")
            elif keyword == "exclusiveMaximum" and v >= bound:
                add(at, keyword, f"must be less than {bound}, got {v}")

    def check_string(v: str, s: Dict[str, Any], at: str) -> None:
        low, high = s.get("minLength"), s.get("maxLength")
        if is_number(low) and len(v) < low:
            add(at, "minLength", f"must have at least {low} characters, got {len(v)}")
        if is_number(high) and len(v) > high:
            add(at, "maxLength", f"must have at most {high} characters, got {len(v)}")
        if "pattern" in s and matches_pattern(v, s["pattern"]) is False:
            add(at, "pattern", f"{_short(v)} does not match the pattern {str(s['pattern'])[:80]}")
        if "format" in s and matches_format(v, s["format"]) is False:
            add(at, "format", f"{_short(v)} is not a valid {s['format']}")

    def check_object(v: Dict[str, Any], s: Dict[str, Any], at: str) -> None:
        props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        required = s.get("required")
        for name in required if isinstance(required, list) else []:
            if name not in v:
                add(at, "required", f"missing required field '{name}'", str(name))
        for key, item in v.items():
            if key in props:
                walk(item, props[key], f"{at}.{key}")
            elif s.get("additionalProperties") is False and not s.get("patternProperties"):
                add(f"{at}.{str(key)[:60]}", "additionalProperties", "undocumented field")
            elif isinstance(s.get("additionalProperties"), dict):
                walk(item, s["additionalProperties"], f"{at}.{key}")

    def check_array(v: List[Any], s: Dict[str, Any], at: str) -> None:
        low, high = s.get("minItems"), s.get("maxItems")
        if is_number(low) and len(v) < low:
            add(at, "minItems", f"must have at least {low} items, got {len(v)}")
        if is_number(high) and len(v) > high:
            add(at, "maxItems", f"must have at most {high} items, got {len(v)}")
        if s.get("uniqueItems") is True:
            seen = {json.dumps(item, sort_keys=True, default=str) for item in v}
            if len(seen) != len(v):
                add(at, "uniqueItems", "items must be unique")
        if isinstance(s.get("items"), dict):
            for i, item in enumerate(v):
                if len(problems) >= limit:
                    break
                walk(item, s["items"], f"{at}[{i}]")

    def walk(v: Any, s: Any, at: str) -> None:
        if len(problems) >= limit or not isinstance(s, dict):
            return
        for part in s["allOf"] if isinstance(s.get("allOf"), list) else []:
            walk(v, part, at)
        for key in ("anyOf", "oneOf"):
            # "This or null", the usual way to write an optional field: say what is wrong with "this".
            options = s.get(key)
            if isinstance(options, list) and {"type": "null"} in options and len(options) == 2:
                if v is not None:
                    walk(v, next(o for o in options if o != {"type": "null"}), at)
                s = {k: x for k, x in s.items() if k != key}
        if isinstance(s.get("anyOf"), list):
            options = [o for o in s["anyOf"] if isinstance(o, dict)]
            if options and all(find_violations(v, o, at, 1) for o in options):
                add(at, "anyOf", f"value {_short(v)} matches none of the allowed types")
                return
            # Matched an option; constraints next to anyOf (type, required, properties...) still apply.
        if isinstance(s.get("oneOf"), list):
            options = [o for o in s["oneOf"] if isinstance(o, dict)]
            matched = sum(1 for o in options if not find_violations(v, o, at, 1))
            if options and matched != 1:
                add(at, "oneOf", f"value {_short(v)} must match exactly one allowed schema (matched {matched})")
                return
        if v is None and s.get("nullable"):
            return
        kind = s.get("type")
        kinds = kind if isinstance(kind, list) else ([kind] if kind else [])
        if kinds and not any(matches_type(v, k) for k in kinds):
            expected = "/".join(str(k) for k in kinds)
            add(at, "type", f"expected {expected}, got {type(v).__name__} ({_short(v)})")
            return
        if isinstance(s.get("enum"), list) and v not in s["enum"]:
            add(at, "enum", f"{str(v)[:60]!r} is not one of {s['enum']}"[:300])
        if "const" in s and v != s["const"]:
            add(at, "const", f"must be {str(s['const'])[:60]!r}")
        if is_number(v):
            check_number(v, s, at)
        elif isinstance(v, str):
            check_string(v, s, at)
        elif isinstance(v, dict):
            check_object(v, s, at)
        elif isinstance(v, list):
            check_array(v, s, at)

    walk(value, schema, where)
    return problems


def schema_violations(value: Any, schema: Dict[str, Any], where: str = "body", limit: int = 5) -> List[str]:
    """find_violations() as readable lines, e.g. "body.price: expected number, got str ('9.99')"."""
    return [str(v) for v in find_violations(value, schema, where, limit)]
