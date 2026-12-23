"""
DevPilot AI - Contract coverage.

Lists every rule an endpoint's contract states that a test can check: documented status codes,
required fields, types, limits, formats, allowed values and authentication. It then works out
which of those rules a set of tests exercises, whoever wrote the tests, and builds a test for
each rule that is left.

A request exercises an input rule only when that rule is the one thing wrong with it. If two
things are wrong, a rejection doesn't say which rule the API enforced.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from ..core.placeholders import INVALID_CREDENTIAL, UNIQUE_3, UNIQUE_4, render
from .patterns import pattern_sample
from .schema_check import CHECKED_FORMATS, Violation, find_violations, is_number, limits, matches_type

MAX_FIELDS = 60
MAX_FIELD_DEPTH = 5
MAX_GAP_TESTS = 40            # per endpoint
MAX_LONG_STRING = 5_000       # longest string sent to test a maxLength
MAX_LONG_ARRAY = 200
WRITE_METHODS = ("POST", "PUT", "PATCH")
_BOUND_KEYWORDS = ("minimum", "maximum", "minLength", "maxLength", "minItems", "maxItems")
_BOUNDARY = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
             "minItems", "maxItems", "uniqueItems"}
_NO_AUTH = {"Authorization": ""}
_BAD_AUTH = {"Authorization": INVALID_CREDENTIAL}

NO_VALIDATION_CODE = "the contract documents no 400 or 422 response"
NO_VALID_REQUEST = "a valid request could not be built from the contract"


@dataclass
class Rule:
    """One checkable statement in the contract."""

    id: str        # stable, e.g. "body.items[].quantity:minimum"
    label: str     # e.g. "items[].quantity is at least 1"
    group: str     # "status", "response", "auth", "input" or "limit"
    category: str  # test type that covers it
    reason: str = ""  # why it can't be tested (empty when it can)

    def as_dict(self) -> Dict[str, str]:
        return {"id": self.id, "label": self.label, "group": self.group}


# ---------------------------------------------------------------------------
# Reading the contract
# ---------------------------------------------------------------------------

def contract_from_meta(meta: Dict[str, Any]) -> Dict[str, Any]:
    """The contract as the generator sees it, from an endpoint's stored metadata."""
    return {
        "path": meta.get("path", "/"),
        "method": str(meta.get("method", "GET")).upper(),
        "summary": meta.get("summary") or "",
        "auth_required": bool(meta.get("auth_required")),
        "parameters": meta.get("parameters_schema") or [],
        "request_body_schema": meta.get("request_body_schema") or {},
        "declared_responses": meta.get("responses_schema") or {},
    }


def body_schema_of(raw: Any) -> Dict[str, Any]:
    """The JSON schema of a request body, stored either directly or as {"schema": ...}."""
    if not isinstance(raw, dict) or raw.get("_media_type"):
        return {}
    inner = raw.get("schema")
    if isinstance(inner, dict) and "properties" not in raw and "type" not in raw:
        return inner
    return raw


def unsupported_body(contract: Dict[str, Any]) -> str:
    """The media type of a request body that isn't JSON (a file or a form), or ""."""
    raw = contract.get("request_body_schema")
    return str(raw.get("_media_type") or "") if isinstance(raw, dict) and contract["method"] in WRITE_METHODS else ""


def _merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """Two schemas that both apply, as one."""
    merged = {**a, **b}
    props = {**(a.get("properties") or {}), **(b.get("properties") or {})}
    required = [r for s in (a, b) if isinstance(s.get("required"), list) for r in s["required"]]
    if props:
        merged["properties"] = props
    if required:
        merged["required"] = list(dict.fromkeys(required))
    return merged


def resolve(schema: Any, depth: int = 0) -> Dict[str, Any]:
    """Merge allOf and pick the first non-null anyOf/oneOf option, so a value can be built and fields listed."""
    if not isinstance(schema, dict) or depth > 20:
        return {}
    for key in ("anyOf", "oneOf"):
        if isinstance(schema.get(key), list):
            option = next((o for o in schema[key] if isinstance(o, dict) and o.get("type") != "null"), None)
            schema = {k: v for k, v in schema.items() if k != key}
            if option is not None:
                schema = _merge(schema, resolve(option, depth + 1))
    if isinstance(schema.get("allOf"), list):
        parts = schema["allOf"]
        schema = {k: v for k, v in schema.items() if k != "allOf"}
        for part in parts:
            schema = _merge(schema, resolve(part, depth + 1))
    return schema


_resolve = resolve


def _kind(schema: Dict[str, Any]) -> Optional[str]:
    kind = schema.get("type")
    if isinstance(kind, list):
        kinds = [k for k in kind if k != "null"]
        return kinds[0] if len(kinds) == 1 else None
    return kind if isinstance(kind, str) else None


def _fields(schema: Dict[str, Any], path: str = "body", depth: int = 0) -> Iterable[Tuple[str, Dict[str, Any]]]:
    """(path, schema) of every field in a body, with array items written as "items[]"."""
    schema = _resolve(schema)
    yield path, schema
    if depth >= MAX_FIELD_DEPTH:
        return
    for name, sub in (schema.get("properties") or {}).items():
        if isinstance(sub, dict) and not sub.get("readOnly"):
            yield from _fields(sub, f"{path}.{name}", depth + 1)
    if isinstance(schema.get("items"), dict):
        yield from _fields(schema["items"], f"{path}[]", depth + 1)


def status_codes(contract: Dict[str, Any]) -> List[int]:
    return sorted(int(c) for c in contract.get("declared_responses") or {} if str(c).isdigit())


def validation_codes(contract: Dict[str, Any]) -> List[int]:
    """Documented codes for an invalid request, the usual one first."""
    codes = status_codes(contract)
    return [c for c in (422, 400) if c in codes]


def success_code(contract: Dict[str, Any]) -> Optional[int]:
    return next((c for c in status_codes(contract) if 200 <= c < 300), None)


def params_in(contract: Dict[str, Any], location: str) -> List[Dict[str, Any]]:
    return [p for p in contract.get("parameters") or [] if isinstance(p, dict) and p.get("in") == location and p.get("name")]


def is_login(contract: Dict[str, Any]) -> bool:
    props = _resolve(body_schema_of(contract.get("request_body_schema"))).get("properties") or {}
    return (not contract.get("auth_required") and "password" in props and 401 in status_codes(contract)
            and bool(re.search(r"(login|signin|sign-in|token|session)", contract["path"], re.IGNORECASE)))


# ---------------------------------------------------------------------------
# Listing the rules
# ---------------------------------------------------------------------------

def _field_rules(path: str, schema: Dict[str, Any], check_type: bool = True) -> Iterable[Rule]:
    name = path.split(".", 1)[1] if "." in path else path
    kind = _kind(schema)

    def rule(keyword: str, label: str) -> Rule:
        return Rule(f"{path}:{keyword}", f"{name} {label}", "input", "boundary" if keyword in _BOUNDARY else "negative")

    def allowed(keyword: str, bound: Any, unit: str = "") -> Rule:
        return Rule(f"{path}:{keyword}:allowed", f"{name} accepts its limit of {bound}{unit}", "limit", "boundary")

    if check_type and kind in ("string", "integer", "number", "boolean", "array", "object"):
        yield rule("type", f"must be {'an' if kind[0] in 'aio' else 'a'} {kind}")
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        yield rule("enum", "must be one of the listed values")
        return  # limits on a fixed list of values add nothing
    if kind in ("integer", "number"):
        words = {"minimum": "is at least", "maximum": "is at most", "exclusiveMinimum": "is more than",
                 "exclusiveMaximum": "is less than"}
        for keyword, bound in limits(schema).items():
            yield rule(keyword, f"{words[keyword]} {bound}")
            if keyword in _BOUND_KEYWORDS:
                yield allowed(keyword, bound)
    if kind == "string":
        if is_number(schema.get("minLength")) and schema["minLength"] > 0:
            yield rule("minLength", f"has at least {schema['minLength']} characters")
            yield allowed("minLength", schema["minLength"], " characters")
        if is_number(schema.get("maxLength")):
            yield rule("maxLength", f"has at most {schema['maxLength']} characters")
            yield allowed("maxLength", schema["maxLength"], " characters")
        if isinstance(schema.get("pattern"), str):
            yield rule("pattern", f"matches {schema['pattern'][:60]}")
        if schema.get("format") in CHECKED_FORMATS:
            yield rule("format", f"is a valid {schema['format']}")
    if kind == "array":
        if is_number(schema.get("minItems")) and schema["minItems"] > 0:
            yield rule("minItems", f"has at least {schema['minItems']} items")
            yield allowed("minItems", schema["minItems"], " items")
        if is_number(schema.get("maxItems")):
            yield rule("maxItems", f"has at most {schema['maxItems']} items")
            yield allowed("maxItems", schema["maxItems"], " items")
        if schema.get("uniqueItems") is True:
            yield rule("uniqueItems", "has no duplicates")


def list_rules(contract: Dict[str, Any]) -> List[Rule]:
    """Every rule in the contract that a test could check."""
    rules: List[Rule] = []
    codes = status_codes(contract)
    success = success_code(contract)
    login = is_login(contract)
    media = unsupported_body(contract)
    for code in codes:
        if code >= 500 or 300 <= code < 400 or code < 200:
            continue
        category = "positive" if code < 300 else ("security" if code in (401, 403) else "negative")
        rule = Rule(f"status:{code}", f"returns {code}", "status", category)
        if code == success and login:
            rule.reason = "signing in needs a real account"
        elif code == success and media:
            rule.reason = f"the request body is {media}, which isn't supported"
        rules.append(rule)
        if code < 300 and (contract["declared_responses"].get(str(code)) or {}).get("schema"):
            rules.append(Rule(f"response:{code}", f"{code} response matches its schema", "response", "positive", rule.reason))
    if contract.get("auth_required"):
        rules.append(Rule("auth:missing", "rejects a request without credentials", "auth", "security"))
        rules.append(Rule("auth:invalid", "rejects invalid credentials", "auth", "security"))

    inputs: List[Rule] = []
    for location in ("path", "query"):
        for p in params_in(contract, location):
            schema = _resolve(p.get("schema"))
            path = f"{location}.{p['name']}"
            if location == "query" and p.get("required"):
                inputs.append(Rule(f"query:required:{p['name']}", f"{p['name']} is required", "input", "negative"))
            # Every query or path value is text on the wire, so only numbers and booleans have a wrong type.
            inputs += _field_rules(path, schema, check_type=_kind(schema) in ("integer", "number", "boolean"))
    if contract["method"] in WRITE_METHODS:
        body = body_schema_of(contract.get("request_body_schema"))
        for path, schema in list(_fields(body))[:MAX_FIELDS] if body else []:
            required = schema.get("required")
            for name in required if isinstance(required, list) else []:
                full = f"{path}.{name}".split(".", 1)[1]
                inputs.append(Rule(f"{path}:required:{name}", f"{full} is required", "input", "negative"))
            if schema.get("additionalProperties") is False:
                inputs.append(Rule(f"{path}:additionalProperties", "rejects undocumented fields", "input", "negative"))
            if path != "body":
                inputs += _field_rules(path, schema)
    no_code = not validation_codes(contract)
    for rule in inputs:
        if rule.group == "input" and no_code:
            rule.reason = NO_VALIDATION_CODE
        if rule.group == "limit" and (login or success is None):
            rule.reason = "signing in needs a real account" if login else "the contract documents no success response"
    # Path parameters' own limits can't be accepted unless that exact resource exists.
    rules += [r for r in inputs if not (r.group == "limit" and r.id.startswith("path."))]
    return rules


# ---------------------------------------------------------------------------
# Measuring what a test exercises
# ---------------------------------------------------------------------------

def _coerce(value: Any, schema: Dict[str, Any]) -> Any:
    """A query or path value as the type its text would be read as."""
    kind = _kind(schema)
    if isinstance(value, str) and kind in ("integer", "number"):
        try:
            return int(value) if kind == "integer" else float(value)
        except ValueError:
            return value
    if kind == "string" and not isinstance(value, str):
        return str(value)
    return value


def request_violations(contract: Dict[str, Any], case: Dict[str, Any]) -> List[Violation]:
    """Everything in a test's request that breaks the contract."""
    found: List[Violation] = []
    for location, key in (("path", "path_params"), ("query", "query_params")):
        values = render(case.get(key) or {})
        for p in params_in(contract, location):
            if p["name"] in values:
                schema = _resolve(p.get("schema"))
                found += find_violations(_coerce(values[p["name"]], schema), schema, f"{location}.{p['name']}", 10)
            elif location == "query" and p.get("required"):
                found.append(Violation("query", "required", "missing required parameter", p["name"]))
    if contract["method"] in WRITE_METHODS:
        schema = body_schema_of(contract.get("request_body_schema"))
        if schema:
            found += find_violations(render(case.get("request_body") or {}), schema, "body", 20)
    return found


def _rule_id(v: Violation) -> str:
    path = re.sub(r"\[\d+\]", "[]", v.path)
    if v.keyword == "required":
        return f"{path}:required:{v.field}"
    if v.keyword == "additionalProperties":
        return f"{path.rsplit('.', 1)[0]}:additionalProperties"
    return f"{path}:{v.keyword}"


def _at_limits(value: Any, schema: Dict[str, Any], path: str, depth: int = 0) -> Set[str]:
    """Rules whose exact bound this value sits on."""
    schema = _resolve(schema)
    hits: Set[str] = set()
    size = value if is_number(value) else (len(value) if isinstance(value, (str, list)) else None)
    keywords = ("minimum", "maximum") if is_number(value) else (
        ("minLength", "maxLength") if isinstance(value, str) else ("minItems", "maxItems"))
    for keyword in keywords:
        if size is not None and is_number(schema.get(keyword)) and schema[keyword] == size:
            hits.add(f"{path}:{keyword}:allowed")
    if depth < MAX_FIELD_DEPTH and isinstance(value, dict):
        for key, item in value.items():
            if key in (schema.get("properties") or {}):
                hits |= _at_limits(item, schema["properties"][key], f"{path}.{key}", depth + 1)
    if depth < MAX_FIELD_DEPTH and isinstance(value, list) and isinstance(schema.get("items"), dict):
        for item in value[:20]:
            hits |= _at_limits(item, schema["items"], f"{path}[]", depth + 1)
    return hits


def rules_exercised(contract: Dict[str, Any], case: Dict[str, Any], actual_status: Optional[int] = None) -> Set[str]:
    """IDs of the rules this test checks. `actual_status` is what the API returned, once known."""
    expected = case.get("expected_status")
    seen = actual_status if actual_status is not None else expected
    hits: Set[str] = {f"status:{seen}", f"response:{seen}"}
    auth = next((v for k, v in (case.get("request_headers") or {}).items() if k.lower() == "authorization"), None)
    denied = auth == "" or auth == INVALID_CREDENTIAL
    violations = request_violations(contract, case)
    if denied:
        if not violations and expected in (401, 403):
            hits.add("auth:missing" if auth == "" else "auth:invalid")
        return hits
    if len(violations) == 1 and isinstance(expected, int) and 400 <= expected < 500:
        hits.add(_rule_id(violations[0]))
    elif not violations and isinstance(expected, int) and 200 <= expected < 300:
        query = render(case.get("query_params") or {})
        for p in params_in(contract, "query"):
            if p["name"] in query:
                schema = _resolve(p.get("schema"))
                hits |= _at_limits(_coerce(query[p["name"]], schema), schema, f"query.{p['name']}")
        if contract["method"] in WRITE_METHODS:
            hits |= _at_limits(render(case.get("request_body") or {}), body_schema_of(contract.get("request_body_schema")), "body")
    return hits


def measure(contract: Dict[str, Any], cases: List[Dict[str, Any]], results: List[Dict[str, Any]],
            unreachable: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Coverage of one endpoint after its tests ran.

    `results` are matched to `cases` by position. A rule is "broken" when a test that checks it
    failed, "tested" when every test that checks it passed, otherwise "untested" with a reason.
    """
    outcome: Dict[str, bool] = {}
    not_returned: Set[str] = set()
    for case, result in zip(cases, results):
        if result.get("actual_status") is None:
            continue  # never reached the API, so it proves nothing
        passed = bool(result.get("is_passed"))
        if not passed and result["actual_status"] != case.get("expected_status"):
            not_returned.add(f"status:{case.get('expected_status')}")
        for rule_id in rules_exercised(contract, case, result["actual_status"]):
            if rule_id.startswith("status:"):
                outcome.setdefault(rule_id, True)  # seen in a real response
            elif rule_id.startswith("response:"):
                outcome[rule_id] = outcome.get(rule_id, True) and result.get("schema_ok") is not False
            else:
                # A wrong response body doesn't mean this rule is broken: the request was answered as it should be.
                held = passed or (result.get("schema_ok") is False and result["actual_status"] == case.get("expected_status"))
                outcome[rule_id] = outcome.get(rule_id, True) and held
    for rule_id in not_returned:
        outcome.setdefault(rule_id, False)  # a test called for this status and the API never gave it
    rows = []
    for rule in list_rules(contract):
        if rule.id in outcome:
            rows.append({**rule.as_dict(), "state": "tested" if outcome[rule.id] else "broken"})
        else:
            reason = rule.reason or (unreachable or {}).get(rule.id) or "no test checked it"
            rows.append({**rule.as_dict(), "state": "untested", "reason": reason})
    return {"rules": rows, **summarize(rows)}


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    tested = sum(1 for r in rows if r["state"] != "untested")
    return {
        "total": len(rows),
        "tested": tested,
        "broken": sum(1 for r in rows if r["state"] == "broken"),
        "percent": round(100.0 * tested / len(rows), 1) if rows else 0.0,
    }


# ---------------------------------------------------------------------------
# Writing tests for the rules nothing checks yet
# ---------------------------------------------------------------------------

def _title(path: str, keyword: str, schema: Dict[str, Any]) -> str:
    name = path.split(".", 1)[1] if "." in path else ""
    if keyword.startswith("required:"):
        missing = keyword.split(":", 1)[1]
        return f"Missing '{f'{name}.' if name else ''}{missing}' is rejected"
    bound = schema.get(keyword)
    return {
        "type": f"Wrong type for '{name}' is rejected",
        "enum": f"Unlisted value for '{name}' is rejected",
        "minimum": f"'{name}' below {bound} is rejected",
        "maximum": f"'{name}' above {bound} is rejected",
        "exclusiveMinimum": f"'{name}' at its exclusive minimum is rejected",
        "exclusiveMaximum": f"'{name}' at its exclusive maximum is rejected",
        "minLength": f"'{name}' shorter than {bound} characters is rejected",
        "maxLength": f"'{name}' longer than {bound} characters is rejected",
        "pattern": f"'{name}' that doesn't match its pattern is rejected",
        "format": f"'{name}' that isn't a valid {schema.get('format')} is rejected",
        "minItems": f"Fewer than {bound} items in '{name}' is rejected",
        "maxItems": f"More than {bound} items in '{name}' is rejected",
        "uniqueItems": f"Duplicate items in '{name}' are rejected",
        "additionalProperties": "An undocumented field is rejected",
    }.get(keyword, f"Invalid '{name}' is rejected")


class GapFiller:
    """Builds one request per missing rule by changing a single thing in a valid request."""

    def __init__(self, contract: Dict[str, Any]) -> None:
        from ..llm.contract_synthesizer import sample_value, sample_value_checked

        self._sample = sample_value
        self.contract = contract
        self.schema = body_schema_of(contract.get("request_body_schema"))
        self.has_body = contract["method"] in WRITE_METHODS and bool(self.schema)
        self.codes = validation_codes(contract)
        self.success = success_code(contract)
        body, complete = sample_value_checked(self.schema, unique=UNIQUE_3) if self.has_body else ({}, True)
        self.body = body
        self.path_params = {p["name"]: sample_value(p.get("schema") or {}, p["name"]) for p in params_in(contract, "path")}
        self.query = {p["name"]: sample_value(p.get("schema") or {}, p["name"])
                      for p in params_in(contract, "query") if p.get("required")}
        base = {"path_params": self.path_params, "query_params": self.query, "request_body": self.body}
        self.valid = complete and not unsupported_body(contract) and not request_violations(contract, base)

    def case(self, name: str, description: str, category: str, expected: int, *, body: Any = None,
             params: Optional[Dict[str, Any]] = None, query: Optional[Dict[str, Any]] = None,
             headers: Optional[Dict[str, str]] = None, accept: Iterable[int] = (), review: bool = False) -> Dict[str, Any]:
        documented = self.contract["declared_responses"]
        checks: Dict[str, Any] = {}
        schema = (documented.get(str(expected)) or {}).get("schema")
        if schema and expected < 300:
            checks["response_schema"] = schema
        also = [c for c in accept if c != expected and str(c) in documented]
        if also:
            checks["accept_statuses"] = also
        return {
            "name": name[:200], "description": description, "category": category,
            "priority": "critical" if category == "security" else "medium",
            "request_headers": {"Content-Type": "application/json", **(headers or {})},
            "path_params": dict(self.path_params if params is None else params),
            "query_params": dict(self.query if query is None else query),
            "request_body": self.body if body is None else body,
            "expected_status": expected, "expected_response_checks": checks,
            "source_references": ["OpenAPI contract: coverage"], "requires_review": review,
        }

    # -- values -----------------------------------------------------------------

    def _candidates(self, schema: Dict[str, Any], keyword: str) -> List[Any]:
        kind, bound = _kind(schema), schema.get(keyword)
        if keyword == "type":
            return {"string": [12345], "integer": ["not-a-number"], "number": ["not-a-number"],
                    "boolean": ["not-a-boolean"], "array": ["not-a-list"], "object": ["not-an-object"]}.get(kind or "", [])
        if keyword in ("minimum", "maximum"):
            return [bound - 1 if keyword == "minimum" else bound + 1]
        if keyword in ("exclusiveMinimum", "exclusiveMaximum"):
            return [limits(schema).get(keyword)]
        if keyword == "minLength":
            return ["x" * (int(bound) - 1)] if bound <= MAX_LONG_STRING else []
        if keyword == "maxLength":
            if bound > MAX_LONG_STRING:
                return []
            n = int(bound) + 1
            return ["x" * n, "x" * max(1, n - 12) + "@example.com"]
        if keyword == "pattern":
            valid = self._sample(schema)
            tail = [f"{valid}!", valid[:-1]] if isinstance(valid, str) and valid else []
            return [*tail, "!!not valid!!", "0", "zz", " " * 12]
        if keyword == "format":
            return {"email": ["not-an-email"], "uuid": ["not-a-uuid"], "date": ["2030-02-31", "not-a-date"],
                    "date-time": ["2030-02-31T25:00:00Z", "not-a-date-time"], "ipv4": ["999.1.1.1"],
                    "ipv6": ["not-an-ip"], "uri": ["not a uri"]}.get(schema.get("format"), [])
        if keyword == "enum":
            values = schema["enum"]
            if all(is_number(v) for v in values):
                return [max(values) + 1]
            return ["not-an-option", "other", "x"]
        if keyword == "minItems":
            return [self._items(schema, int(bound) - 1)]
        if keyword == "maxItems":
            return [self._items(schema, int(bound) + 1)] if bound < MAX_LONG_ARRAY else []
        if keyword == "uniqueItems":
            one = self._items(schema, 1)
            return [one * max(2, int(schema.get("minItems") or 0))] if one else []
        return []

    def _items(self, schema: Dict[str, Any], count: int) -> Optional[List[Any]]:
        """`count` valid items, all different when the contract asks for that."""
        item = _resolve(schema.get("items"))
        if count <= 0:
            return []
        if not schema.get("uniqueItems"):
            return [self._sample(item)] * count
        if isinstance(item.get("enum"), list):
            return item["enum"][:count] if len(item["enum"]) >= count else None
        first = self._sample(item)
        if is_number(first):
            return [first + i for i in range(count)]
        if isinstance(first, str) and not any(k in item for k in ("pattern", "format")):
            return [f"{first} {i}" for i in range(count)]
        return [first] if count == 1 else None

    def _at_bound(self, schema: Dict[str, Any], keyword: str, path: str) -> Any:
        bound = schema[keyword]
        if keyword in ("minimum", "maximum"):
            return int(bound) if _kind(schema) == "integer" else bound
        if keyword in ("minItems", "maxItems"):
            return self._items(schema, int(bound)) if bound <= MAX_LONG_ARRAY else None
        if bound > MAX_LONG_STRING:
            return None
        if "password" in path.lower():
            return ("Aa1!" + "x" * int(bound))[:int(bound)]  # strength rules are rarely in the contract
        return f"{{{{fill:{int(bound)}}}}}"  # new every time, in case the field has to be unique

    # -- body editing -----------------------------------------------------------

    def _edit(self, path: str, value: Any = None, remove: bool = False, base: Any = None) -> Optional[Any]:
        """A copy of the valid body with one field changed. Missing parents are filled in."""
        if not path.startswith("body.") or not isinstance(self.body, dict):
            return None  # only object bodies are edited field by field
        body = json.loads(json.dumps(self.body if base is None else base))
        steps = re.findall(r"\.([^.\[\]]+)|(\[\])", path[len("body"):])
        parent: Any = body
        schema = _resolve(self.schema)
        for i, (name, _) in enumerate(steps):
            last = i == len(steps) - 1
            if name:
                sub = _resolve((schema.get("properties") or {}).get(name))
                if not isinstance(parent, dict):
                    return None
                if last:
                    if remove:
                        parent.pop(name, None)
                    else:
                        parent[name] = value
                    return body
                if parent.get(name) is None:
                    parent[name] = self._sample(sub, name)
                parent, schema = parent[name], sub
            else:
                sub = _resolve(schema.get("items"))
                if not isinstance(parent, list):
                    return None
                if not parent:
                    parent.append(self._sample(sub))
                if last:
                    parent[0] = value
                    return body
                parent, schema = parent[0], sub
        return None

    def _schema_at(self, path: str) -> Dict[str, Any]:
        location, _, name = path.partition(".")
        if location in ("path", "query"):
            return _resolve(next((p.get("schema") for p in params_in(self.contract, location) if p["name"] == name), {}))
        return next((s for p, s in _fields(self.schema) if p == path), {})

    # -- one rule ---------------------------------------------------------------

    def build(self, rule: Rule, cases: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], str]:
        """A test for `rule`, or the reason there can't be one."""
        if rule.group == "status":
            return self._status_case(rule, cases)
        if rule.group == "response":
            return None, "the API never returned this response"
        if not self.valid:
            return None, NO_VALID_REQUEST
        if rule.group == "auth":
            codes = status_codes(self.contract)
            denied = 403 if 403 in codes and 401 not in codes else 401
            missing = rule.id == "auth:missing"
            return self.case(
                f"{'Missing' if missing else 'Invalid'} credentials are rejected with {denied}",
                "Sends no credentials." if missing else "Sends a credential the API never issued.",
                "security", denied, headers=_NO_AUTH if missing else _BAD_AUTH, accept=(403,)), ""
        if rule.group == "limit":
            return None, "handled together"
        return self._invalid_case(rule)

    def _invalid_case(self, rule: Rule) -> Tuple[Optional[Dict[str, Any]], str]:
        path, _, keyword = rule.id.partition(":")
        expected = self.codes[0]
        title = _title(path, keyword, self._schema_at(path) if "." in path else {})
        about = f"Everything else in the request is valid. The contract says: {rule.label}."
        if keyword.startswith("required:"):
            name = keyword.split(":", 1)[1]
            if path == "query":
                query = {k: v for k, v in self.query.items() if k != name}
                return self.case(title, about, rule.category, expected, query=query, accept=self.codes), ""
            body = self._edit(f"{path}.{name}", remove=True)
            return (self.case(title, about, rule.category, expected, body=body, accept=self.codes), "") if body is not None \
                else (None, NO_VALID_REQUEST)
        if keyword == "additionalProperties":
            body = self._edit(f"{path}.undocumented_field", "x")
            return (self.case(title, about, rule.category, expected, body=body, accept=self.codes), "") if body is not None \
                else (None, NO_VALID_REQUEST)
        schema = self._schema_at(path)
        for value in self._candidates(schema, keyword):
            if value is None:
                continue
            if path.startswith("query."):
                case = self.case(title, about, rule.category, expected, query={**self.query, path[6:]: value}, accept=self.codes)
            elif path.startswith("path."):
                if not isinstance(value, (int, float)) and (not str(value).strip() or "/" in str(value)):
                    continue  # would change which route is called
                # A malformed ID may also be answered with 404: there is no such resource.
                case = self.case(title, about, rule.category, expected, params={**self.path_params, path[5:]: value},
                                 accept=[*self.codes, 404])
            else:
                body = self._edit(path, value)
                if body is None:
                    return None, NO_VALID_REQUEST
                case = self.case(title, about, rule.category, expected, body=body, accept=self.codes)
            if rule.id in rules_exercised(self.contract, case):
                return case, ""
        return None, "no value breaks only this rule"

    def limit_cases(self, wanted: List[Rule]) -> List[Dict[str, Any]]:
        """Requests that sit exactly on the documented limits, which the API has to accept.

        All lower bounds go into one request and all upper bounds into another.
        """
        if not self.valid or self.success is None:
            return []
        out = []
        for side, word in (("min", "smallest"), ("max", "largest")):
            # Different unique values, so the second request isn't refused as a duplicate of the first.
            body = json.loads(json.dumps(self.body).replace(UNIQUE_3, UNIQUE_3 if side == "min" else UNIQUE_4))
            query, hit = dict(self.query), False
            for rule in wanted:
                path, keyword, _ = rule.id.split(":")
                if not keyword.startswith(side):
                    continue
                schema = self._schema_at(path)
                value = self._at_bound(schema, keyword, path)
                if value is None or find_violations(render(value), schema, path, 1):
                    continue
                if path.startswith("query."):
                    query[path[6:]] = value
                    hit = True
                    continue
                edited = self._edit(path, value, base=body)
                if edited is not None and not find_violations(render(edited), self.schema, "body", 1):
                    body, hit = edited, True
            if hit:
                out.append(self.case(
                    f"The {word} documented values are accepted",
                    f"Sets every limited field to the {word} value the contract allows. All of them have to work.",
                    "boundary", self.success, body=body, query=query))
        return out

    def _status_case(self, rule: Rule, cases: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], str]:
        code = int(rule.id.split(":")[1])
        method, path = self.contract["method"], self.contract["path"]
        if code == self.success:
            if not self.valid:
                return None, NO_VALID_REQUEST
            return self.case(f"Valid {method} {path} returns {code}",
                             "Sends a valid request and checks the response body against the documented schema.",
                             "positive", code), ""
        if code == 404:
            return self._not_found_case()
        if code == 409 and method == "POST":
            first = next((c for c in cases if c["expected_status"] == self.success
                          and not request_violations(self.contract, c)), None)
            if first is None:
                return None, "needs a successful request to repeat"
            return self.case("Sending the same request twice is reported as a conflict",
                             "Repeats an earlier successful request unchanged. The contract documents 409 for duplicates.",
                             "negative", 409, body=first["request_body"], params=first["path_params"],
                             query=first["query_params"]), ""
        return None, "the contract doesn't say what triggers it"

    def _not_found_case(self) -> Tuple[Optional[Dict[str, Any]], str]:
        if not self.valid:
            return None, NO_VALID_REQUEST
        for p in reversed(params_in(self.contract, "path")):
            missing = self._unknown_id(_resolve(p.get("schema")), self.path_params.get(p["name"]))
            if missing is not None:
                return self.case(f"Unknown {p['name']} returns 404",
                                 "Asks for a well-formed ID that doesn't exist. The contract documents 404 for this.",
                                 "negative", 404, params={**self.path_params, p["name"]: missing}), ""
        if self.has_body and isinstance(self.body, dict):
            for path, schema in _fields(self.schema):
                if re.search(r"(_id|Id)$", path):
                    missing = self._unknown_id(schema, None)
                    body = self._edit(path, missing) if missing is not None else None
                    if body is not None:
                        # The contract doesn't tie 404 to this field by name, so a person should confirm it.
                        return self.case(f"A {path.split('.')[-1]} that doesn't exist is rejected",
                                         "Refers to another resource by a well-formed ID that doesn't exist.",
                                         "negative", 404, body=body, accept=(400, 409, 422), review=True), ""
        return None, "nothing in the request refers to a resource"

    def _unknown_id(self, schema: Dict[str, Any], known: Any) -> Any:
        kind = _kind(schema)
        if kind == "integer":
            candidates: List[Any] = [999999, limits(schema).get("maximum")]
        elif schema.get("format") == "uuid":
            candidates = ["00000000-0000-4000-8000-0000deadbeef"]
        elif schema.get("pattern"):
            candidates = [pattern_sample(schema["pattern"], last=True)]
        elif kind == "string" and not schema.get("enum"):
            candidates = ["missing-resource-000"]
        else:
            return None
        return next((c for c in candidates if c is not None and c != known and not find_violations(c, schema, "id", 1)), None)


def fill_gaps(contract: Dict[str, Any], cases: List[Dict[str, Any]], categories: Iterable[str],
              budget: int = MAX_GAP_TESTS) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """Tests for the rules `cases` leave unchecked, plus {rule id: reason} for the ones that can't be."""
    wanted = set(categories)
    covered: Set[str] = set()
    for case in cases:
        covered |= rules_exercised(contract, case)
    filler = GapFiller(contract)
    order = {"status": 0, "response": 1, "auth": 2, "limit": 3, "input": 4}
    rules = sorted(list_rules(contract), key=lambda r: order[r.group])
    unreachable: Dict[str, str] = {}
    new: List[Dict[str, Any]] = []

    def open_rules(group: str) -> List[Rule]:
        return [r for r in rules if r.group == group and r.id not in covered and not r.reason]

    limit_rules = open_rules("limit")
    if limit_rules and "boundary" in wanted:
        for case in filler.limit_cases(limit_rules):
            new.append(case)
            covered |= rules_exercised(contract, case)

    for rule in rules:
        if rule.id in covered or rule.reason:
            continue
        if rule.group == "limit":
            unreachable[rule.id] = "test type turned off" if "boundary" not in wanted else "no valid request sits on this limit"
            continue
        if rule.group == "status" and rule.id.split(":")[1] in ("400", "422"):
            unreachable[rule.id] = "no invalid request was answered with it"  # reached through the input rules
            continue
        if rule.category not in wanted:
            unreachable[rule.id] = "test type turned off"
            continue
        if len(new) >= budget:
            unreachable[rule.id] = f"over the limit of {budget} extra tests per endpoint"
            continue
        case, reason = filler.build(rule, [*cases, *new])
        if case is None:
            unreachable[rule.id] = reason
            continue
        new.append(case)
        covered |= rules_exercised(contract, case)
    return new, {rule_id: reason for rule_id, reason in unreachable.items() if rule_id not in covered}
