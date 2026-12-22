"""
DevPilot AI - Deterministic, contract-grounded test synthesis.

Used by the offline MockLLMProvider (CI, demos, no API key). Instead of fixed templates,
it reads the endpoint contract that the generation prompt already contains (parameters,
request body schema, declared responses) and derives test cases from it:

- positive:  a valid request built from schema examples/defaults/limits, expecting the
             documented success code, with the success response schema asserted
- negative:  a required body field omitted, or a malformed path parameter
- negative:  a non-existent resource id (when 404 is documented)
- boundary:  values just outside documented limits (min-1 / max+1), and negative
             quantities for count-like fields (per the boundary testing guideline)
- security:  the request without credentials when the endpoint requires auth
- regression: re-checks tied to historical bug reports found in the RAG context

Expected statuses are always taken from the contract, so a failing test points at the
target API rather than at the generator.
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from ..core.placeholders import UNIQUE, UNIQUE_2
from ..validation.coverage import request_violations, resolve, unsupported_body
from ..validation.patterns import pattern_sample

_CONTRACT_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)
# Fields that count things (never below zero). Money-like names such as "amount" are left
# out: refunds and adjustments can be negative, so only an explicit minimum bounds them.
_COUNT_LIKE = re.compile(r"(quantity|qty|count|units)", re.IGNORECASE)
_LOGIN_LIKE = re.compile(r"(login|signin|sign-in|token)", re.IGNORECASE)
NO_AUTH_HEADER = {"Authorization": ""}  # empty value: the executor won't inject a token

_FORMAT_SAMPLES = {
    "uuid": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "date": "2030-01-15",
    "date-time": "2030-01-15T10:00:00Z",
    "ipv4": "192.0.2.10",
    "ipv6": "2001:db8::1",
    "uri": "https://example.com/resource",
}

# Specs are user-uploaded, so synthesized values are bounded no matter what the schema says.
MAX_STRING_LENGTH = 256
MAX_ARRAY_ITEMS = 3          # default array length (more only when minItems demands it)
MAX_SAMPLE_NODES = 5_000     # total JSON values in one synthesized payload
MAX_OBJECT_PROPERTIES = 50
MAX_DEPTH = 6


def extract_contract(prompt: str) -> Optional[Dict[str, Any]]:
    """Return the endpoint contract JSON embedded in the generation prompt, if any."""
    for block in _CONTRACT_BLOCK.findall(prompt):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and "path" in data and "method" in data:
            return data
    return None


# ---------------------------------------------------------------------------
# Value synthesis from JSON Schema
# ---------------------------------------------------------------------------

_non_null = resolve


def _clamp_number(value: float, schema: Dict[str, Any]) -> float:
    """Keep a synthesized number inside the schema's documented minimum/maximum."""
    minimum, maximum = schema.get("minimum"), schema.get("maximum")
    if isinstance(maximum, (int, float)) and value > maximum:
        value = maximum
    if isinstance(minimum, (int, float)) and value < minimum:
        value = minimum
    return value


def _node_count(value: Any) -> int:
    """JSON values in `value` once serialized. Shared sub-objects are counted per use,
    but each is measured only once, so this stays cheap however much they repeat."""
    memo: Dict[int, int] = {}

    def count(v: Any) -> int:
        if isinstance(v, str):
            return 1 + len(v) // 64  # long strings count by size, so repeats can't balloon output
        if not isinstance(v, (list, dict)):
            return 1
        if id(v) not in memo:
            children = v if isinstance(v, list) else v.values()
            memo[id(v)] = 1 + sum(count(c) for c in children)
        return memo[id(v)]

    return count(value)


def _within_budget(value: Any, budget: List[int]) -> Any:
    """A spec-supplied example/default/enum value, or None if it would blow the size budget."""
    size = _node_count(value)
    if size > budget[0]:
        budget[0] = 0
        return None
    budget[0] -= size - 1
    return value


def sample_value_checked(schema: Dict[str, Any], name: str = "", unique: str = "") -> Tuple[Any, bool]:
    """Like sample_value, and also says whether every minItems could be honoured.

    Arrays get as many items as minItems requires. If that would make the payload larger
    than MAX_SAMPLE_NODES (a hostile or very demanding spec), arrays fall back to at most
    MAX_ARRAY_ITEMS items and the result is reported as incomplete.
    """
    budget = [MAX_SAMPLE_NODES]
    value = _sample(schema, name, unique, 0, True, budget)
    if budget[0] > 0 and _node_count(value) <= MAX_SAMPLE_NODES:
        return value, True
    # Fallback: short arrays, and a hard budget on values created (deep or wide schemas).
    value = _sample(schema, name, unique, 0, False, [MAX_SAMPLE_NODES])
    if _node_count(value) > MAX_SAMPLE_NODES:  # short arrays still multiply when deeply nested
        value = {} if isinstance(value, dict) else None
    return value, False


def sample_value(schema: Dict[str, Any], name: str = "", unique: str = "") -> Any:
    """Build a valid value for a schema, preferring the contract's own examples.

    Sizes are capped (strings, arrays, object width, nesting depth, total payload) because
    the schema comes from an uploaded spec and must not be able to exhaust memory.
    """
    return sample_value_checked(schema, name, unique)[0]


def _sample(schema: Dict[str, Any], name: str, unique: str, _depth: int, honor_min_items: bool,
            budget: List[int]) -> Any:
    schema = _non_null(schema or {})
    if _depth > MAX_DEPTH or budget[0] <= 0:
        budget[0] = 0  # something was left out, so the sample is incomplete
        return None
    budget[0] -= 1
    if "examples" in schema and schema["examples"]:
        value = _within_budget(schema["examples"][0], budget)
        if unique and isinstance(value, str) and name.lower() in ("email", "username", "login"):
            return _uniquify(value, name, unique)
        return value
    if "example" in schema:
        return _within_budget(schema["example"], budget)
    if "default" in schema and schema["default"] is not None:
        return _within_budget(schema["default"], budget)
    if schema.get("enum"):
        return _within_budget(schema["enum"][0], budget)

    kind = schema.get("type")
    if kind == "string":
        if schema.get("pattern"):
            matching = pattern_sample(schema["pattern"])
            if matching is not None:
                return matching
        if schema.get("format") in _FORMAT_SAMPLES:
            return _FORMAT_SAMPLES[schema["format"]]
        if schema.get("format") == "email" or name.lower() == "email":
            return f"qa.{unique or 'user'}@example.com"
        if "password" in name.lower():
            return "ValidPass123!"
        base = f"sample {name or 'text'}"
        min_len = min(_as_int(schema.get("minLength"), 0), MAX_STRING_LENGTH)
        if len(base) < min_len:
            base = base + "x" * (min_len - len(base))
        max_len = _as_int(schema.get("maxLength"), MAX_STRING_LENGTH)
        return base[: max(0, min(max_len, MAX_STRING_LENGTH))]
    if kind == "integer":
        minimum = schema.get("minimum")
        value = int(minimum) if isinstance(minimum, (int, float)) and minimum > 0 else 1
        return int(_clamp_number(value, schema))
    if kind == "number":
        minimum = schema.get("minimum")
        value = float(minimum) if isinstance(minimum, (int, float)) and minimum > 0 else 1.0
        return float(_clamp_number(value, schema))
    if kind == "boolean":
        return True
    if kind == "array":
        min_items = max(0, _as_int(schema.get("minItems"), 0))
        count = max(1, min_items) if honor_min_items else min(max(1, min_items), MAX_ARRAY_ITEMS)
        if "maxItems" in schema:
            count = min(count, max(0, _as_int(schema.get("maxItems"), count)))
        if count == 0:
            return []
        if count > MAX_SAMPLE_NODES:
            # Can never fit the payload budget; signal the caller to fall back.
            return [None] * (MAX_SAMPLE_NODES + 1)
        item = _sample(schema.get("items", {}), name, unique, _depth + 1, honor_min_items, budget)
        return [item for _ in range(count)]
    if kind == "object" or "properties" in schema:
        props = schema.get("properties", {})
        required = set(schema.get("required", []))
        result = {}
        for prop, prop_schema in list(props.items())[:MAX_OBJECT_PROPERTIES]:
            ps = _non_null(prop_schema)
            if prop in required or any(k in ps for k in ("examples", "example", "default")):
                result[prop] = _sample(prop_schema, prop, unique, _depth + 1, honor_min_items, budget)
        for prop in [n for n in required if isinstance(n, str) and n not in props][:MAX_OBJECT_PROPERTIES]:
            result[prop] = "sample"  # required but never described: any value satisfies the contract
        return result
    return "sample"


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _uniquify(value: str, name: str, unique: str) -> str:
    if "@" in value:
        local, domain = value.split("@", 1)
        return f"{local}.{unique}@{domain}"
    return f"{value[:40]}_{unique}"


# ---------------------------------------------------------------------------
# Contract helpers
# ---------------------------------------------------------------------------

def _declared(contract: Dict[str, Any]) -> Dict[str, Any]:
    return contract.get("declared_responses") or {}


def _has(contract: Dict[str, Any], code: int) -> bool:
    return str(code) in _declared(contract)


def _success(contract: Dict[str, Any]) -> Tuple[int, Optional[Dict[str, Any]]]:
    codes = sorted(int(c) for c in _declared(contract) if str(c).isdigit() and 200 <= int(c) < 300)
    if codes:
        entry = _declared(contract).get(str(codes[0])) or {}
        return codes[0], entry.get("schema") if isinstance(entry, dict) else None
    return (201 if contract["method"] == "POST" else 200), None


def _validation_code(contract: Dict[str, Any]) -> int:
    return 422 if _has(contract, 422) or not _has(contract, 400) else 400


def _body_schema(contract: Dict[str, Any]) -> Dict[str, Any]:
    body = contract.get("request_body_schema") or {}
    if isinstance(body, dict) and body.get("_media_type"):
        return {}
    if isinstance(body, dict) and "schema" in body and isinstance(body["schema"], dict):
        return body["schema"]
    return body if isinstance(body, dict) else {}


def _params(contract: Dict[str, Any], location: str) -> List[Dict[str, Any]]:
    return [p for p in contract.get("parameters") or [] if isinstance(p, dict) and p.get("in") == location]


def _numeric_body_fields(schema: Dict[str, Any], prefix: str = "") -> List[Tuple[str, Dict[str, Any]]]:
    """(dotted path, schema) of numeric fields, descending into objects and array items."""
    found = []
    for prop, prop_schema in (schema.get("properties") or {}).items():
        ps = _non_null(prop_schema)
        path = f"{prefix}{prop}"
        if ps.get("type") in ("integer", "number"):
            found.append((path, ps))
        elif ps.get("type") == "array" and isinstance(ps.get("items"), dict):
            found.extend(_numeric_body_fields(_non_null(ps["items"]), f"{path}[0]."))
        elif ps.get("type") == "object":
            found.extend(_numeric_body_fields(ps, f"{path}."))
    return found


def _set_path(body: Dict[str, Any], dotted: str, value: Any) -> None:
    target: Any = body
    parts = dotted.split(".")
    for part in parts[:-1]:
        if part.endswith("[0]"):
            target = target[part[:-3]][0]
        else:
            target = target[part]
    target[parts[-1]] = value


# ---------------------------------------------------------------------------
# Known-defect regression
# ---------------------------------------------------------------------------

_BUG_BLOCK = re.compile(r"ID:\s*(BUG-[A-Z]{2,5}-\d{2,4})(.*?)(?=ID:\s*BUG-[A-Z]{2,5}-\d{2,4}|\Z)", re.DOTALL)
_BUG_ENDPOINT = re.compile(r"Endpoint:\s*([A-Z]+)\s+(\S+)")


def _norm_path(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path.strip().rstrip("/") or "/")


def _bugs_for_endpoint(rag_context: str, method: str, path: str) -> List[Dict[str, str]]:
    """Bug reports in the retrieved context that were filed against this method and path."""
    bugs: Dict[str, Dict[str, str]] = {}
    for bug_id, text in _BUG_BLOCK.findall(rag_context or ""):
        endpoint = _BUG_ENDPOINT.search(text)
        if not endpoint:
            continue
        if endpoint.group(1).upper() == method and _norm_path(endpoint.group(2)) == _norm_path(path):
            bugs.setdefault(bug_id, {"id": bug_id, "text": text.lower()})
    return [bugs[k] for k in sorted(bugs)]


def _bug_regression(bugs, boundaries, valid_body, body_schema, path_params, int_path_params,
                    auth_required, success_code, validation_code, schema_check, has_404, denied=401):
    """Pick the scenario that re-checks what the endpoint's bug reports describe.

    Returns (name, description, expected status, request overrides), or None when no
    scenario fits; the caller then falls back to a contract smoke test.
    """
    text = " ".join(b["text"] for b in bugs)
    if int_path_params and has_404 and re.search(r"non-existent|not found|does not exist|missing record|404", text):
        pname = int_path_params[0]["name"]
        return ("Regression: unknown " + pname + " still returns 404",
                "A reported defect crashed on IDs that don't exist; checks the endpoint still answers 404, not 5xx.",
                404, {"params": {**path_params, pname: 987654}})
    if isinstance(valid_body, dict) and re.search(r"quantit|negative|<= ?0|zero|boundary|minimum", text):
        body = json.loads(json.dumps(valid_body))
        changed = False
        for dotted, _fs in _numeric_body_fields(body_schema):
            if _COUNT_LIKE.search(dotted.split(".")[-1]):
                try:
                    _set_path(body, dotted, 0)
                    changed = True
                except (KeyError, IndexError, TypeError):
                    continue
        if changed:
            return ("Regression: zero quantity is still rejected",
                    "A reported defect accepted non-positive quantities; re-sends one at zero and expects a validation error.",
                    validation_code, {"body": body})
        if boundaries:
            name, override = boundaries[0]
            return (f"Regression: {name[0].lower()}{name[1:]}",
                    "A reported defect accepted out-of-range values; re-sends one and expects a validation error.",
                    validation_code, override)
    if schema_check and re.search(r"schema|type|string instead|serializ|contract", text):
        return ("Regression: response still matches the documented schema",
                "A reported defect returned fields of the wrong type; repeats the request and validates every item.",
                success_code, {"checks": schema_check, "priority": "high"})
    if auth_required and re.search(r"auth|token|credential|401|unauthori", text):
        return ("Regression: missing credentials are still rejected",
                "A reported defect let unauthenticated requests through; re-sends without credentials.",
                denied, {"headers": NO_AUTH_HEADER, "priority": "critical"})
    return None


# ---------------------------------------------------------------------------
# Test synthesis
# ---------------------------------------------------------------------------

def synthesize_test_cases(contract: Dict[str, Any], categories: List[str], rag_context: str = "") -> List[Dict[str, Any]]:
    method = str(contract.get("method", "GET")).upper()
    path = str(contract.get("path", "/"))
    auth_required = bool(contract.get("auth_required"))
    unique = UNIQUE

    segments = [seg for seg in path.split("/") if seg and not seg.startswith("{")]
    tag = re.sub(r"[^A-Za-z0-9]", "", segments[-1] if segments else "ROOT").upper()[:8] or "ROOT"
    prefix = f"TC-{method[:3]}-{tag}"

    success_code, success_schema = _success(contract)
    validation_code = _validation_code(contract)
    body_schema = _body_schema(contract)
    is_write = method in ("POST", "PUT", "PATCH")
    valid_body, body_complete = sample_value_checked(body_schema, unique=unique) if (is_write and body_schema) else ({}, True)
    path_params = {p["name"]: sample_value(p.get("schema", {}), p["name"]) for p in _params(contract, "path")}
    query_params = {
        p["name"]: sample_value(p.get("schema", {}), p["name"])
        for p in _params(contract, "query")
        if p.get("required")
    }
    is_login = (not auth_required) and "password" in (body_schema.get("properties") or {}) and bool(_LOGIN_LIKE.search(path)) and _has(contract, 401)

    cases: List[Dict[str, Any]] = []
    counter = iter(range(1, 100))

    def add(category: str, name: str, description: str, expected: int, *, body=None, params=None,
            query=None, headers=None, checks=None, refs=None, priority="high", review=False) -> None:
        cases.append({
            "test_id_code": f"{prefix}-{next(counter):03d}",
            "name": name,
            "description": description,
            "category": category,
            "priority": priority,
            "request_headers": {"Content-Type": "application/json", **(headers or {})},
            "path_params": dict(path_params if params is None else params),
            "query_params": dict(query_params if query is None else query),
            "request_body": valid_body if body is None else body,
            "expected_status": expected,
            "expected_response_checks": checks or {},
            "source_references": refs or ["OpenAPI contract"],
            "requires_review": review,
        })

    schema_check = {"response_schema": success_schema} if success_schema else {}

    # 1. Positive: valid request, documented success code, response schema asserted
    if is_login:
        add("negative", f"Reject unknown credentials on {method} {path}",
            "Well-formed credentials for an account that does not exist must be rejected with 401.",
            401, refs=["OpenAPI contract: 401 response"], priority="critical")
    else:
        add("positive", f"Valid {method} {path} returns {success_code} with a contract-compliant body",
            f"Sends a request built from the contract's examples and limits and checks both the status "
            f"code and the response body against the documented {success_code} schema.",
            success_code, checks=schema_check, priority="critical",
            refs=["OpenAPI contract: request schema", f"OpenAPI contract: {success_code} response schema"])

    # 2. Negative: required body field omitted
    required = list(body_schema.get("required") or [])
    if is_write and required and isinstance(valid_body, dict):
        missing = required[-1]
        bad_body = {k: v for k, v in valid_body.items() if k != missing}
        add("negative", f"Missing required field '{missing}' is rejected",
            f"Omits the required '{missing}' property; the contract documents {validation_code} for invalid payloads.",
            validation_code, body=bad_body, refs=["OpenAPI contract: required properties"])

    # 3. Negative: malformed or unknown path parameter
    int_path_params = [p for p in _params(contract, "path") if _non_null(p.get("schema", {})).get("type") == "integer"]
    if int_path_params:
        pname = int_path_params[0]["name"]
        if _has(contract, 404):
            add("negative", f"Unknown {pname} returns 404 (not a server error)",
                f"Requests a {pname} that does not exist. The contract documents 404; anything else, "
                f"especially a 5xx, is a defect.",
                404, params={**path_params, pname: 999999}, refs=["OpenAPI contract: 404 response"])
        if _has(contract, 422):
            add("negative", f"Non-numeric {pname} is rejected with 422",
                f"Sends a string where the contract requires an integer {pname}.",
                422, params={**path_params, pname: "not-a-number"}, refs=["OpenAPI contract: path parameter type"])

    # 4. Boundary: just outside documented limits
    boundaries: List[Tuple[str, Dict[str, Any]]] = []
    from_guideline = set()  # limits the contract doesn't state itself
    for p in _params(contract, "query"):
        ps = _non_null(p.get("schema", {}))
        if "maximum" in ps:
            boundaries.append((f"Query '{p['name']}' above maximum ({int(ps['maximum'])}) is rejected",
                               {"query": {**query_params, p["name"]: int(ps["maximum"]) + 1}}))
        if "minimum" in ps:
            boundaries.append((f"Query '{p['name']}' below minimum ({int(ps['minimum'])}) is rejected",
                               {"query": {**query_params, p["name"]: int(ps["minimum"]) - 1}}))
    if is_write and isinstance(valid_body, dict):
        for dotted, fs in _numeric_body_fields(body_schema):
            if len(boundaries) >= 3:  # only three are used; don't copy the body for more
                break
            field = dotted.split(".")[-1]
            if "minimum" in fs:
                low = fs["minimum"] - 1
            elif _COUNT_LIKE.search(field):
                low = -1  # boundary guideline: always test zero and negative integers
            else:
                continue
            if fs.get("type") == "integer":
                low = int(low)
            body = json.loads(json.dumps(valid_body))
            try:
                _set_path(body, dotted, low)
            except (KeyError, IndexError, TypeError):
                continue
            boundaries.append((f"'{dotted}' below allowed range ({low}) is rejected", {"body": body}))
            if "minimum" not in fs:
                from_guideline.add(boundaries[-1][0])
    for name, override in boundaries[:3]:
        if name in from_guideline:
            add("boundary", name,
                "The contract sets no lower limit for this field. The QA guideline says a count can't be negative, "
                f"and the contract answers invalid requests with {validation_code}.",
                validation_code, refs=["QA guideline: boundary testing rules"], review=True, **override)
        else:
            add("boundary", name,
                f"Sends a value just outside the documented range; the contract documents {validation_code}.",
                validation_code, refs=["OpenAPI contract: field limits", "QA guideline: boundary testing rules"],
                **override)

    # 5. Security: no credentials on a protected endpoint
    if auth_required:
        denied = 403 if _has(contract, 403) and not _has(contract, 401) else 401
        add("security", f"{method} {path} without credentials is rejected with {denied}",
            f"Removes the Authorization header. The contract documents {denied} for this; a 2xx means an authentication bypass.",
            denied, headers=NO_AUTH_HEADER, priority="critical",
            refs=["OpenAPI contract: security requirement", "QA guideline: auth security rules"])

    # 6. Regression: re-check known defects reported for this exact endpoint, or a schema smoke test
    known_bugs = _bugs_for_endpoint(rag_context, method, path)
    regression = _bug_regression(known_bugs, boundaries, valid_body, body_schema, path_params,
                                 int_path_params, auth_required, success_code, validation_code, schema_check,
                                 has_404=_has(contract, 404),
                                 denied=403 if _has(contract, 403) and not _has(contract, 401) else 401) if known_bugs else None
    if regression:
        name, description, expected, kwargs = regression
        ids = [b["id"] for b in known_bugs]
        add("regression", f"{name} ({', '.join(ids[:2])})", description, expected, refs=ids[:3], **kwargs)
    elif not is_login:
        # Fresh unique values so create-style endpoints don't hit a duplicate (409) from the positive test.
        smoke_body = sample_value(body_schema, unique=UNIQUE_2) if (is_write and body_schema) else {}
        add("regression", f"Regression smoke: {method} {path} still honours its contract",
            "Repeats the happy path to catch contract drift between releases.",
            success_code, body=smoke_body, checks=schema_check,
            refs=[b["id"] for b in known_bugs][:3] or ["OpenAPI contract"], priority="medium")

    if not body_complete:
        # The contract demands a bigger payload than we will build, so a request we expect to
        # succeed can't be produced honestly. Drop those cases instead of reporting false failures.
        cases = [c for c in cases if c["expected_status"] != success_code]
    # The same goes for bodies that aren't JSON, and for schemas no valid value was found for.
    cases = [c for c in cases if c["expected_status"] != success_code
             or not (unsupported_body(contract) or request_violations(contract, c))]

    # Only the requested categories, even if that leaves nothing (e.g. no security tests
    # apply to a public endpoint): never substitute a test the caller didn't ask for.
    wanted = set(categories or [])
    return [c for c in cases if not wanted or c["category"] in wanted]
