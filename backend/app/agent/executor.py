"""
DevPilot AI - Isolated Test Harness Executor.
Executes declarative test cases against target APIs using HTTPX,
captures evidentiary request/response telemetry, and validates assertions.
"""

import time
import urllib.parse
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
import httpx

from ..schemas.test_case import GeneratedTestCaseItem
from ..core.config import settings
from ..core.urls import has_dot_segments, is_under, relative_to_target


_SENSITIVE_HEADER_MARKERS = ("auth", "cookie", "token", "secret", "password", "api-key", "apikey", "x-api", "session")


def _is_sensitive_header(name: str) -> bool:
    """True for headers that may carry credentials and must never be persisted in clear text."""
    lowered = name.lower()
    return any(marker in lowered for marker in _SENSITIVE_HEADER_MARKERS)


def _matches_type(v: Any, kind: Any) -> bool:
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


def schema_violations(value: Any, schema: Dict[str, Any], where: str = "body", limit: int = 5) -> List[str]:
    """Return up to `limit` places where a JSON value does not match a (dereferenced) JSON schema.

    Supports the subset OpenAPI responses use: type, properties/required, items,
    anyOf/oneOf, enum and nullable.
    """
    problems: List[str] = []

    def walk(v: Any, s: Dict[str, Any], at: str) -> None:
        if len(problems) >= limit or not isinstance(s, dict):
            return
        if isinstance(s.get("anyOf"), list):
            options = [o for o in s["anyOf"] if isinstance(o, dict)]
            if not any(not schema_violations(v, o, at, 1) for o in options):
                problems.append(f"{at}: value {str(v)[:40]!r} matches none of the allowed types")
                return
            # Matched an option; constraints next to anyOf (type, required, properties...) still apply.
        if isinstance(s.get("oneOf"), list):
            options = [o for o in s["oneOf"] if isinstance(o, dict)]
            matches = sum(1 for o in options if not schema_violations(v, o, at, 1))
            if matches != 1:
                problems.append(f"{at}: value {str(v)[:40]!r} must match exactly one allowed schema (matched {matches})")
                return
        if v is None and s.get("nullable"):
            return
        kind = s.get("type")
        kinds = kind if isinstance(kind, list) else ([kind] if kind else [])
        if kinds and not any(_matches_type(v, k) for k in kinds):
            expected = "/".join(str(k) for k in kinds)
            problems.append(f"{at}: expected {expected}, got {type(v).__name__} ({str(v)[:40]!r})")
            return
        if "enum" in s and v not in s["enum"]:
            problems.append(f"{at}: {v!r} is not one of {s['enum']}")
        if isinstance(v, dict):
            for req in s.get("required", []):
                if req not in v:
                    problems.append(f"{at}: missing required field '{req}'")
            for key, sub in (s.get("properties") or {}).items():
                if key in v:
                    walk(v[key], sub, f"{at}.{key}")
        elif isinstance(v, list) and isinstance(s.get("items"), dict):
            for i, item in enumerate(v):
                if len(problems) >= limit:
                    break
                walk(item, s["items"], f"{at}[{i}]")

    walk(value, schema, where)
    return problems[:limit]


@dataclass
class ExecutionResultItem:
    """Evidentiary result from executing a single test case."""
    test_id_code: str
    test_name: str
    category: str
    expected_status: int
    actual_status: Optional[int]
    is_passed: bool
    response_time_ms: float
    request_sent: Dict[str, Any]
    response_headers: Dict[str, str] = field(default_factory=dict)
    response_body: Optional[Any] = None
    assertion_evidence: List[str] = field(default_factory=list)
    error_type: Optional[str] = None
    error_message: Optional[str] = None


class TestHarnessExecutor:
    """Executes declarative test cases safely and deterministically against target services."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 10.0,
        allowed_hosts: Optional[List[str]] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.allowed_hosts = allowed_hosts or settings.ALLOWED_TARGET_HOSTS

    def _validate_host_security(self, url: str) -> None:
        """Enforce SSRF guardrail checking host allowlist."""
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("Security violation: only http:// and https:// targets are allowed.")
        host = (parsed.hostname or "").lower()
        if host not in [h.lower() for h in self.allowed_hosts]:
            raise ValueError(
                f"Security violation: Target host '{host}' is not in ALLOWED_TARGET_HOSTS ({self.allowed_hosts})."
            )
        if has_dot_segments(url):
            raise ValueError("Security violation: target paths may not contain '.' or '..' segments.")
        if settings.DEMO_MODE:
            # The public demo shares one target (the sample API, whose admin password is public).
            # Requests must stay inside it, and its admin routes are off limits, so uploaded
            # specs can't use the agent to reach other local ports, this server's own API, or
            # the demo target's admin controls.
            relative = relative_to_target(url, settings.DEMO_TARGET_BASE_URL)
            if relative is None:
                raise ValueError("Security violation: in the demo, tests can only target the bundled sample API.")
            if is_under(relative, "/admin"):
                raise ValueError("Security violation: the demo target's admin routes can't be tested.")

    async def execute_test(
        self,
        endpoint_path: str,
        http_method: str,
        test_case: GeneratedTestCaseItem,
        auth_token_override: Optional[str] = None,
    ) -> ExecutionResultItem:
        """Execute a single test case and collect telemetry."""
        # Interpolate path params into path
        resolved_path = endpoint_path
        for param_key, param_val in test_case.path_params.items():
            resolved_path = resolved_path.replace(f"{{{param_key}}}", str(param_val))

        full_url = f"{self.base_url}{resolved_path}"
        self._validate_host_security(full_url)

        headers = dict(test_case.request_headers)
        if auth_token_override and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {auth_token_override}"

        # Request payload record (sanitized)
        request_record = {
            "method": http_method.upper(),
            "url": full_url,
            "headers": {k: ("***" if _is_sensitive_header(k) else v) for k, v in headers.items()},
            "query_params": test_case.query_params,
            "body": test_case.request_body,
        }

        assertion_evidence: List[str] = []
        start_time = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                req_kwargs: Dict[str, Any] = {
                    "method": http_method.upper(),
                    "url": full_url,
                    "headers": headers,
                    "params": test_case.query_params or None,
                }
                if http_method.upper() in ("POST", "PUT", "PATCH") and test_case.request_body:
                    req_kwargs["json"] = test_case.request_body

                resp = await client.request(**req_kwargs)
                latency_ms = (time.perf_counter() - start_time) * 1000.0

                actual_status = resp.status_code
                try:
                    resp_body = resp.json()
                except Exception:
                    resp_body = resp.text

                # Check status code assertion
                status_matched = (actual_status == test_case.expected_status)
                if status_matched:
                    assertion_evidence.append(
                        f"Status code check PASSED: Received HTTP {actual_status} (expected {test_case.expected_status})"
                    )
                else:
                    assertion_evidence.append(
                        f"Status code check FAILED: Received HTTP {actual_status} (expected {test_case.expected_status})"
                    )

                # Custom response checks
                checks_passed = True
                checks = test_case.expected_response_checks or {}
                if checks.get("check_error_field_present"):
                    has_error = isinstance(resp_body, dict) and any(k in resp_body for k in ("error", "detail", "message"))
                    if has_error:
                        assertion_evidence.append("Error field check PASSED: Response contains standard error field.")
                    else:
                        assertion_evidence.append("Error field check FAILED: Response does not contain 'error' or 'detail'.")
                        checks_passed = False

                schema_problems: List[str] = []
                response_schema = checks.get("response_schema")
                if status_matched and isinstance(response_schema, dict) and response_schema:
                    schema_problems = schema_violations(resp_body, response_schema)
                    if schema_problems:
                        checks_passed = False
                        assertion_evidence.append(
                            "Response schema check FAILED: " + "; ".join(schema_problems)
                        )
                    else:
                        assertion_evidence.append("Response schema check PASSED: body matches the documented schema.")

                is_passed = status_matched and checks_passed
                error_type = None if is_passed else ("assertion_error" if actual_status != 500 else "server_crash")
                if is_passed:
                    error_msg = None
                elif not status_matched:
                    error_msg = f"Expected status {test_case.expected_status}, received {actual_status}"
                elif schema_problems:
                    error_msg = "Response body violates the documented schema: " + "; ".join(schema_problems)
                else:
                    error_msg = "Response checks failed: " + "; ".join(
                        e for e in assertion_evidence if "FAILED" in e
                    )

                return ExecutionResultItem(
                    test_id_code=test_case.test_id_code,
                    test_name=test_case.name,
                    category=test_case.category,
                    expected_status=test_case.expected_status,
                    actual_status=actual_status,
                    is_passed=is_passed,
                    response_time_ms=latency_ms,
                    request_sent=request_record,
                    response_headers={k: ("***" if _is_sensitive_header(k) else v) for k, v in resp.headers.items()},
                    response_body=resp_body,
                    assertion_evidence=assertion_evidence,
                    error_type=error_type,
                    error_message=error_msg,
                )

        except (httpx.ConnectError, httpx.ConnectTimeout) as conn_err:
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            return ExecutionResultItem(
                test_id_code=test_case.test_id_code,
                test_name=test_case.name,
                category=test_case.category,
                expected_status=test_case.expected_status,
                actual_status=None,
                is_passed=False,
                response_time_ms=latency_ms,
                request_sent=request_record,
                assertion_evidence=["Connection failed: Host unreachable or connection refused."],
                error_type="connect_error",
                error_message=f"Target connection failed: {str(conn_err)}",
            )
        except httpx.TimeoutException as timeout_err:
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            return ExecutionResultItem(
                test_id_code=test_case.test_id_code,
                test_name=test_case.name,
                category=test_case.category,
                expected_status=test_case.expected_status,
                actual_status=None,
                is_passed=False,
                response_time_ms=latency_ms,
                request_sent=request_record,
                assertion_evidence=[f"Request timed out after {self.timeout_seconds}s."],
                error_type="timeout",
                error_message=f"Request timed out: {str(timeout_err)}",
            )
        except Exception as exc:
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            return ExecutionResultItem(
                test_id_code=test_case.test_id_code,
                test_name=test_case.name,
                category=test_case.category,
                expected_status=test_case.expected_status,
                actual_status=None,
                is_passed=False,
                response_time_ms=latency_ms,
                request_sent=request_record,
                assertion_evidence=[f"Execution exception: {str(exc)}"],
                error_type="execution_exception",
                error_message=str(exc),
            )
