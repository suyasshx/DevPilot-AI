"""
DevPilot AI - Send a set of tests for one endpoint. Used by first runs and by reruns.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..schemas.test_case import GeneratedTestCaseItem
from ..validation.coverage import contract_from_meta, measure, summarize
from .consistency import ConsistencyCheck, applicable, coverage_rows
from .executor import TestHarnessExecutor
from .metrics import classify, status_of
from .resources import ResourceResolver


@dataclass
class EndpointOutcome:
    """What happened to the tests of one endpoint. `sent` and `results` line up by position."""

    meta: Dict[str, Any]
    sent: List[Dict[str, Any]] = field(default_factory=list)
    results: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, str]] = field(default_factory=list)
    consistency: List[Dict[str, Any]] = field(default_factory=list)

    def coverage(self, unreachable: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Which contract rules these results checked."""
        rules = measure(contract_from_meta(self.meta), self.sent, self.results, unreachable)["rules"]
        if self.skipped:
            for row in rules:
                if row["state"] == "untested" and row["reason"] == "no test checked it":
                    row["reason"] = self.skipped[0]["reason"]
        rules += self.consistency
        return {"method": self.meta["method"], "path": self.meta["path"], "rules": rules, **summarize(rules)}


async def run_tests(
    executor: TestHarnessExecutor,
    resolver: ResourceResolver,
    meta: Dict[str, Any],
    tests: List[Dict[str, Any]],
    log: Callable[[str], None],
    emit: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> EndpointOutcome:
    """Send `tests` in order, filling in real IDs first. Raises TargetNotAllowed if the endpoint is off limits."""
    executor.check_target(meta["path"])
    outcome = EndpointOutcome(meta)
    second_look = applicable(resolver, meta)
    looked: List[Optional[bool]] = []

    for test in tests:
        prepared, reason = await resolver.prepare(meta, test)
        if reason:
            outcome.skipped.append({"test_id_code": test["test_id_code"], "name": test["name"], "reason": reason})
            log(f"[EXECUTION] Skipped {test['test_id_code']}: {reason}.")
            continue
        check = None
        if second_look and 200 <= prepared["expected_status"] < 300 and True not in looked:
            check = ConsistencyCheck(resolver, meta, prepared, second_look)
            await check.before()
        result = await executor.execute_test(
            endpoint_path=meta["path"],
            http_method=meta["method"],
            test_case=GeneratedTestCaseItem(**prepared),
            auth_token_override=resolver.credential,
            security=meta.get("security"),
            responses=meta.get("responses_schema"),
            has_body=bool(meta.get("request_body_schema")),
        )
        if check:
            looked.append(await check.after(result))
        outcome.sent.append(prepared)
        outcome.results.append(vars(result))
        if emit:
            category = classify(vars(result)).category
            emit("result", {"test_id_code": result.test_id_code, "name": result.test_name, "status": status_of(category),
                            "failure_category": category, "method": meta["method"], "path": meta["path"]})
    outcome.consistency = coverage_rows(second_look, looked)
    return outcome
