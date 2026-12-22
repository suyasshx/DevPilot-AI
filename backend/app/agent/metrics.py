"""
DevPilot AI - Run metrics, computed the same way for first runs, whole-API runs and reruns.
"""

from typing import Any, Dict, List, Optional, Tuple

from .classifier import FailureClassification, FailureTaxonomyClassifier

CATEGORIES = ("none", "generation_error", "invalid_test", "contract_violation", "execution_error", "infrastructure_failure")
# Crashes and unreachable targets are counted apart from failures: passed + failed + errors == total.
ERROR_CATEGORIES = ("execution_error", "infrastructure_failure")


def classify(result: Dict[str, Any]) -> FailureClassification:
    """Why a test failed, from what was expected and what came back."""
    if result.get("is_passed"):
        return FailureClassification("none", 1.0, "All status and schema assertions passed.", "None", False)
    return FailureTaxonomyClassifier.classify(
        expected_status=result.get("expected_status", 200),
        actual_status=result.get("actual_status"),
        error_type=result.get("error_type"),
        error_message=result.get("error_message"),
        response_body=result.get("response_body"),
    )


def status_of(category: str) -> str:
    return "passed" if category == "none" else ("error" if category in ERROR_CATEGORIES else "failed")


def percentile(values: List[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))] if ordered else 0.0


def compute(categories: List[str], latencies: List[float], rejected: int = 0,
            coverage: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Metrics for a set of results. `rejected` counts generated tests that never ran because
    they contradicted the contract and couldn't be repaired."""
    total = len(categories)
    counts = {name: categories.count(name) for name in CATEGORIES}
    passed = counts["none"]
    errors = sum(counts[c] for c in ERROR_CATEGORIES)
    written = total + rejected
    share = lambda part, whole, empty: round(100.0 * part / whole, 2) if whole else empty  # noqa: E731
    metrics = {
        "total_tests": total,
        "passed_tests": passed,
        "failed_tests": total - passed - errors,
        "error_tests": errors,
        "rejected_tests": rejected,
        "pass_rate": share(passed, total, 0.0),
        "contract_compliance_rate": share(total - counts["contract_violation"], total, 100.0),
        "structural_validity_rate": share(total, written, 100.0),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        "p95_latency_ms": round(percentile(latencies, 0.95), 2),
        "taxonomy_breakdown": counts,
    }
    if coverage is not None:
        metrics["coverage"] = coverage
    return metrics


def merge_coverage(per_endpoint: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Totals across endpoints, keeping each endpoint's rules for the coverage view."""
    total = sum(e["total"] for e in per_endpoint)
    tested = sum(e["tested"] for e in per_endpoint)
    return {
        "total": total,
        "tested": tested,
        "broken": sum(e["broken"] for e in per_endpoint),
        "percent": round(100.0 * tested / total, 1) if total else 0.0,
        "endpoints": per_endpoint,
    }


def unique_codes(cases: List[Dict[str, Any]], used: Optional[set] = None) -> Tuple[List[Dict[str, Any]], set]:
    """Give every test its own ID: results are linked to tests, and to URLs, by it."""
    used = set() if used is None else used
    out = []
    for case in cases:
        code = base = str(case.get("test_id_code") or "TC-UNNAMED")[:56]
        n = 2
        while code in used:
            code, n = f"{base}-{n}", n + 1
        used.add(code)
        out.append({**case, "test_id_code": code})
    return out, used
