"""
DevPilot AI - Real IDs for tests that need an existing resource.

GET /bookings/{booking_id} can only succeed with a booking that exists. For each ID in a path
(and for body fields such as guest_id) the resolver tries, in order: a value the caller gave,
the contract's example, a resource it creates through the contract's own POST endpoint, and the
first item of the matching list endpoint. When nothing works the test is skipped with a reason
instead of being reported as an API bug.
"""

import re
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..core.placeholders import UNIQUE, render
from ..validation.coverage import body_schema_of, contract_from_meta, params_in, request_violations
from ..validation.schema_check import find_violations
from .executor import TargetNotAllowed, TestHarnessExecutor

_MAX_DEPTH = 3
_WRAPPERS = ("data", "item", "result")


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path.rstrip("/") or "/")


def _singular(word: str) -> str:
    word = word.lower().replace("-", "_")
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("sses", "xes", "ches", "shes")):
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


class ResourceResolver:
    """Finds or creates the resources a set of tests refers to. Results are cached per run."""

    def __init__(
        self,
        executor: TestHarnessExecutor,
        endpoints: List[Dict[str, Any]],
        credential: Optional[str] = None,
        path_params: Optional[Dict[str, Any]] = None,
        read_only: bool = False,
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.executor = executor
        self.by_route = {(e["method"].upper(), _norm(e["path"])): e for e in endpoints}
        self.credential = credential
        self.given = path_params or {}
        self.read_only = read_only
        self.log = log or (lambda _: None)
        self._cache: Dict[str, Any] = {}

    async def prepare(self, meta: Dict[str, Any], case: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        """The test with real IDs filled in, or the reason it can't run (second value)."""
        contract = contract_from_meta(meta)
        expected = case.get("expected_status", 0)
        needs_access = 200 <= expected < 300 or expected == 409
        if expected == 404:
            return case, ""  # asks for something that doesn't exist, on purpose
        broken = {v.path for v in request_violations(contract, case)}
        params = dict(case.get("path_params") or {})
        destructive = contract["method"] == "DELETE"
        for p in params_in(contract, "path"):
            name = p["name"]
            if f"path.{name}" in broken:
                continue  # a malformed ID, on purpose
            schema = p.get("schema") or {}
            if not destructive:
                if name in self.given:
                    params[name] = self.given[name]
                    continue
                if any(k in schema for k in ("example", "examples", "default")) or schema.get("enum"):
                    continue
            collection = contract["path"].split(f"{{{name}}}")[0].rstrip("/")
            found, reason = await self._resource(collection, name, schema, params, fresh=destructive)
            if found is not None:
                params[name] = found
            elif needs_access:
                return case, reason
        case = {**case, "path_params": params}
        if contract["method"] in ("POST", "PUT", "PATCH") and case.get("request_body"):
            body, reason = await self._fill_references(
                case["request_body"], body_schema_of(contract["request_body_schema"]), "body", broken, 0, params)
            if reason and needs_access:
                return case, reason
            case["request_body"] = body
        return case, ""

    # -- finding resources --------------------------------------------------------

    async def _resource(self, collection: str, param: str, schema: Dict[str, Any], outer: Dict[str, Any],
                        fresh: bool = False, depth: int = 0) -> Tuple[Any, str]:
        key = render(collection)
        for k, v in outer.items():
            key = key.replace(f"{{{k}}}", str(v))
        if not fresh and key in self._cache:
            return self._cache[key]
        answer = await self._find(collection, param, schema, outer, fresh, depth)
        if not fresh:
            self._cache[key] = answer
        return answer

    async def _find(self, collection: str, param: str, schema: Dict[str, Any], outer: Dict[str, Any],
                    fresh: bool, depth: int) -> Tuple[Any, str]:
        noun = _singular(collection.rsplit("/", 1)[-1] or "resource")
        candidates: List[Any] = []
        created = await self._create(collection, param, schema, outer, noun, depth)
        if created is not None:
            candidates.append(created)
        if fresh:
            # Never delete something the agent didn't create itself.
            return (created, "") if created is not None else (None, f"needs a {noun} the agent can create and then delete")
        listed = await self._first_listed(collection, param, schema, outer)
        if listed is not None:
            candidates.append(listed)
        if schema.get("type") == "integer":
            candidates.append(1)
        if not candidates:
            return None, f"no existing {noun} to test with"
        detail = self.by_route.get(("GET", _norm(f"{collection}/{{x}}")))
        if detail is None:
            return candidates[0], ""
        name = detail["path"].rsplit("{", 1)[-1].rstrip("}")
        for value in candidates:
            status, _ = await self._call("GET", detail, {**outer, name: value}, None)
            # 5xx and other surprises are worth testing; only "not yours" and "not there" rule a value out.
            if status is not None and status not in (401, 403, 404):
                return value, ""
        return None, f"no existing {noun} this credential can read"

    async def _create(self, collection: str, param: str, schema: Dict[str, Any], outer: Dict[str, Any],
                      noun: str, depth: int) -> Any:
        meta = self.by_route.get(("POST", _norm(collection)))
        if meta is None or self.read_only or depth >= _MAX_DEPTH:
            return None
        from ..llm.contract_synthesizer import sample_value

        body_schema = body_schema_of(meta.get("request_body_schema"))
        body = sample_value(body_schema, unique=UNIQUE) if body_schema else None
        if body is not None:
            body, reason = await self._fill_references(body, body_schema, "body", set(), depth + 1, outer)
            if reason:
                return None
            body = render(body, uuid.uuid4().hex[:8])
        status, answer = await self._call("POST", meta, outer, body)
        found = _id_in(answer, param, noun, schema) if status and 200 <= status < 300 else None
        if found is not None:
            self.log(f"[SETUP] Created a {noun} to test with: POST {collection} returned {str(found)[:40]}")
        return found

    async def _first_listed(self, collection: str, param: str, schema: Dict[str, Any], outer: Dict[str, Any]) -> Any:
        meta = self.by_route.get(("GET", _norm(collection)))
        if meta is None or any(p.get("in") == "query" and p.get("required") for p in meta.get("parameters_schema") or []):
            return None
        status, answer = await self._call("GET", meta, outer, None)
        if status != 200:
            return None
        rows = answer if isinstance(answer, list) else next(
            (v for v in answer.values() if isinstance(v, list)), None) if isinstance(answer, dict) else None
        return _id_in(rows[0], param, _singular(collection.rsplit("/", 1)[-1]), schema) if rows else None

    async def _call(self, method: str, meta: Dict[str, Any], values: Dict[str, Any], body: Any) -> Tuple[Optional[int], Any]:
        # The same resource may be called {id} in one path and {user_id} in another: match by position.
        names = re.findall(r"\{([^}]+)\}", meta["path"])
        params = {n: values[n] if n in values else v for n, v in zip(names, values.values())}
        try:
            return await self.executor.request(method, meta["path"], params, body, self.credential, meta.get("security"))
        except TargetNotAllowed:
            return None, None

    # -- references inside bodies ---------------------------------------------------

    async def _fill_references(self, value: Any, schema: Any, at: str, broken: set, depth: int,
                               outer: Optional[Dict[str, Any]] = None) -> Tuple[Any, str]:
        """Replace made-up IDs of other resources ("guest_id") with real ones, where there's a way to get one."""
        outer = outer or {}
        if not isinstance(schema, dict) or depth > _MAX_DEPTH + 2:
            return value, ""
        if isinstance(value, dict):
            out = dict(value)
            for key, item in value.items():
                sub = (schema.get("properties") or {}).get(key)
                if not isinstance(sub, dict):
                    continue
                path = f"{at}.{key}"
                match = re.fullmatch(r"(.+?)(?:_id|Id)", key)
                known = any(k in sub for k in ("example", "examples", "default", "enum"))
                if match and not known and not isinstance(item, (dict, list)) and path not in broken:
                    collection = self._collection_of(match.group(1), outer)
                    if collection:
                        found, reason = await self._resource(collection, key, sub, outer, depth=depth + 1)
                        if found is None:
                            return value, reason
                        out[key] = found
                else:
                    out[key], reason = await self._fill_references(item, sub, path, broken, depth + 1, outer)
                    if reason:
                        return value, reason
            return out, ""
        if isinstance(value, list) and isinstance(schema.get("items"), dict):
            items = []
            for i, item in enumerate(value):
                filled, reason = await self._fill_references(item, schema["items"], f"{at}[{i}]", broken, depth + 1, outer)
                if reason:
                    return value, reason
                items.append(filled)
            return items, ""
        return value, ""

    def _collection_of(self, noun: str, outer: Dict[str, Any]) -> Optional[str]:
        """The path that lists or creates `noun`, if the IDs in it are ones we already have."""
        noun = re.sub(r"(?<!^)(?=[A-Z])", "_", noun).lower()
        for (method, _), meta in self.by_route.items():
            path = meta["path"].rstrip("/")
            if method in ("POST", "GET") and set(re.findall(r"\{([^}]+)\}", path)) <= set(outer):
                if _singular(path.rsplit("/", 1)[-1]) == noun:
                    return path
        return None


def _id_in(answer: Any, param: str, noun: str, schema: Dict[str, Any]) -> Any:
    """The resource ID in a response object, if one fits the parameter's schema."""
    if not isinstance(answer, dict):
        return None
    for key in (param, "id", f"{noun}_id", f"{noun}Id", "uuid", "_id"):
        value = answer.get(key)
        if isinstance(value, (str, int)) and not isinstance(value, bool) and not find_violations(value, schema, "id", 1):
            return value
    for wrapper in (*_WRAPPERS, noun):
        if isinstance(answer.get(wrapper), dict):
            return _id_in(answer[wrapper], param, noun, schema)
    return None
