"""
DevPilot AI - Checks that need a second request.

A response can match the contract and still be untrue: an update that was never saved, a delete
that removed nothing, or another customer's record. After a successful test these checks read
the resource back and compare. They only fail on clear contradictions; anything that has an
innocent explanation (no permission to read it, a soft delete that changes the record) passes
or is left out.
"""

import re
from typing import Any, Dict, List, Optional

from .executor import ExecutionResultItem
from .resources import ResourceResolver, _id_in, _norm, _singular

RULES = {
    "echo": "returns the resource that was asked for",
    "read_back": "a saved change can be read back",
    "gone": "a deleted resource is gone",
}


def _detail_of(resolver: ResourceResolver, meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The GET endpoint for a single resource that belongs to this endpoint."""
    path = meta["path"].rstrip("/")
    if meta["method"] == "POST":
        path = "" if path.endswith("}") else f"{path}/{{x}}"
    elif not path.endswith("}"):
        path = ""
    return resolver.by_route.get(("GET", _norm(path))) if path else None


def applicable(resolver: ResourceResolver, meta: Dict[str, Any]) -> Optional[str]:
    """Which check fits this endpoint, if any."""
    detail = _detail_of(resolver, meta)
    if detail is None:
        return None
    return {"GET": "echo", "POST": "read_back", "PUT": "read_back", "PATCH": "read_back", "DELETE": "gone"}.get(meta["method"])


class ConsistencyCheck:
    """One check around one test: call before() first, then after() with the result."""

    def __init__(self, resolver: ResourceResolver, meta: Dict[str, Any], case: Dict[str, Any], kind: str) -> None:
        self.resolver, self.meta, self.case, self.kind = resolver, meta, case, kind
        self.detail = _detail_of(resolver, meta) or {}
        self.snapshot: Any = None

    async def _read(self, values: Dict[str, Any]) -> tuple:
        return await self.resolver._call("GET", self.detail, values, None)

    async def before(self) -> None:
        if self.kind == "gone":
            status, self.snapshot = await self._read(self.case["path_params"])
            if status != 200:
                self.kind = ""  # can't see it now, so its absence later proves nothing

    async def after(self, result: ExecutionResultItem) -> Optional[bool]:
        """True or False when the check could be made, None when it couldn't. Failures are added to `result`."""
        if not self.kind or not result.is_passed or not (200 <= (result.actual_status or 0) < 300):
            return None
        problem = await getattr(self, f"_{self.kind}")(result)
        if problem is None:
            return None
        label = {"echo": "Identity", "read_back": "Read-back", "gone": "Deletion"}[self.kind]
        if problem:
            result.assertion_evidence.append(f"{label} check FAILED: {problem}")
            result.is_passed, result.error_type, result.error_message = False, "assertion_error", problem
            return False
        result.assertion_evidence.append(f"{label} check PASSED: {RULES[self.kind]}.")
        return True

    async def _echo(self, result: ExecutionResultItem) -> Optional[str]:
        names = re.findall(r"\{([^}]+)\}", self.meta["path"])
        body = result.response_body
        if not names or not isinstance(body, dict):
            return None
        asked = self.case["path_params"].get(names[-1])
        got = body.get(names[-1], body.get("id"))
        if asked is None or got is None or isinstance(got, (dict, list)):
            return None
        return "" if str(asked).lower() == str(got).lower() else f"asked for {asked}, got {got}"

    async def _read_back(self, result: ExecutionResultItem) -> Optional[str]:
        written = result.response_body
        sent = result.request_sent.get("body")
        if not isinstance(written, dict) or not isinstance(sent, dict):
            return None
        values = dict(self.case["path_params"])
        if self.meta["method"] == "POST":
            name = self.detail["path"].rsplit("{", 1)[-1].rstrip("}")
            noun = _singular(self.meta["path"].rstrip("/").rsplit("/", 1)[-1])
            new_id = _id_in(written, name, noun, {})
            if new_id is None:
                return None
            values[name] = new_id
        status, stored = await self._read(values)
        if status != 200 or not isinstance(stored, dict):
            return None
        # Only fields that were sent and that the API itself confirmed: anything else may change on its own.
        fields = [k for k in sent if k in written and k in stored]
        wrong = [f"{k} was saved as {written[k]!r} but reads back as {stored[k]!r}" for k in fields if stored[k] != written[k]]
        return "; ".join(wrong[:3])[:500] if wrong else ("" if fields else None)

    async def _gone(self, result: ExecutionResultItem) -> Optional[str]:
        status, now = await self._read(self.case["path_params"])
        if status is None:
            return None
        # A soft delete changes something (a status, a timestamp); a delete that did nothing doesn't.
        return "the resource is still there, unchanged, after it was deleted" if status == 200 and now == self.snapshot else ""


def coverage_rows(kind: Optional[str], outcomes: List[Optional[bool]]) -> List[Dict[str, Any]]:
    """The coverage entry for this endpoint's check."""
    if not kind:
        return []
    made = [o for o in outcomes if o is not None]
    row = {"id": f"consistency:{kind}", "label": RULES[kind], "group": "consistency",
           "state": ("tested" if all(made) else "broken") if made else "untested"}
    if not made:
        row["reason"] = "the resource could not be read back"
    return [row]
