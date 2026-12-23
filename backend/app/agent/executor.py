"""
DevPilot AI - Isolated Test Harness Executor.
Sends declarative test cases to the target API with HTTPX, records what was sent and what came
back (credentials masked), and checks the status code and response body against the contract.
"""

import base64
import re
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..core.config import settings
from ..core.placeholders import INVALID_CREDENTIAL, TOKEN, render
from ..core.urls import has_dot_segments, is_under, relative_to_target
from ..schemas.test_case import GeneratedTestCaseItem
from ..validation.schema_check import Violation, find_violations, schema_violations

__all__ = ["ExecutionResultItem", "TargetNotAllowed", "TestHarnessExecutor", "apply_credentials", "schema_violations"]

_SENSITIVE_HEADER_MARKERS = ("auth", "cookie", "token", "secret", "password", "api-key", "apikey", "x-api", "session")
MAX_STORED_BODY_BYTES = 256 * 1024


class TargetNotAllowed(ValueError):
    """The request would leave the allowed targets (SSRF guard)."""


def _is_sensitive_header(name: str) -> bool:
    """True for headers that may carry credentials and must never be persisted in clear text."""
    lowered = name.lower()
    return any(marker in lowered for marker in _SENSITIVE_HEADER_MARKERS)


class Redactor:
    """Removes a credential from anything that is stored, wherever the API puts it.

    Masking known header names isn't enough: a contract can call its key header anything, and
    some APIs quote the key in their answer.
    """

    MIN_LENGTH = 8  # shorter values would blank out ordinary text

    def __init__(self, credential: Optional[str]) -> None:
        secrets = {credential or ""}
        if credential and ":" in credential:  # user:password, sent base64-encoded
            secrets |= {base64.b64encode(credential.encode()).decode(), credential.split(":", 1)[1]}
        self.secrets = sorted((s for s in secrets if len(s) >= self.MIN_LENGTH), key=len, reverse=True)

    def clean(self, value: Any) -> Any:
        """Copy of a JSON value without the credential."""
        if isinstance(value, str):
            for secret in self.secrets:
                value = value.replace(secret, "***")
            return value
        if isinstance(value, dict):
            return {self.clean(k): self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        return value

    def clean_message(self, text: str) -> str:
        """Like clean(), for messages, which may quote only the beginning of a long credential."""
        for secret in self.secrets:
            start = text.find(secret[: self.MIN_LENGTH])
            while start >= 0:
                end = start
                while end < len(text) and end - start < len(secret) and text[end] == secret[end - start]:
                    end += 1
                text = text[:start] + "***" + text[end:]
                start = text.find(secret[: self.MIN_LENGTH], start + 3)
        return text


def _describe(violations: List[Violation], limit: int = 5) -> List[str]:
    """Readable problems, with the same one in every item of a list reported once."""
    groups: Dict[Tuple[str, str, str], List[Violation]] = {}
    for v in violations:
        groups.setdefault((re.sub(r"\[\d+\]", "[]", v.path), v.keyword, v.field), []).append(v)
    return [str(g[0]) + (f" (and {len(g) - 1} more like it)" if len(g) > 1 else "") for g in list(groups.values())[:limit]]


def _scheme(security: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """The first documented security scheme we can fill in; bearer tokens when none is documented."""
    for scheme in security or []:
        if scheme.get("type") in ("http", "apiKey", "oauth2", "openIdConnect"):
            return scheme
    return {"type": "http", "scheme": "bearer"}


def apply_credentials(
    headers: Dict[str, str],
    query: Dict[str, Any],
    credential: Optional[str],
    security: Optional[List[Dict[str, Any]]] = None,
    expects_success: bool = False,
) -> Tuple[Dict[str, str], Dict[str, Any], Optional[str]]:
    """Put the caller's credential where the contract says it belongs.

    Returns (headers, query, name of the header or query parameter it was put in, if any). A test asks for no
    credentials with an empty Authorization header, or for a bad one with {{INVALID}}. Any other
    value it wrote itself is kept, unless the test needs to get in: a generator can't know a
    real token, so its made-up one is replaced.
    """
    headers, query = dict(headers), dict(query)
    name = next((k for k in headers if k.lower() == "authorization"), None)
    written = headers.get(name) if name else None
    if written == "":
        del headers[name]
        return headers, query, None
    if written == INVALID_CREDENTIAL:
        credential = "invalid-credential"
    elif written is not None and TOKEN not in written and not (expects_success and credential):
        return headers, query, None
    if name:
        del headers[name]
    if not credential:
        return headers, query, None

    scheme = _scheme(security)
    if scheme["type"] == "apiKey":
        where, key = scheme.get("in", "header"), str(scheme.get("name") or "X-API-Key")
        if where == "query":
            query[key] = credential
            return headers, query, key
        if where == "cookie":
            headers["Cookie"] = f"{key}={credential}"
            return headers, query, "Cookie"
        headers[key] = credential
        return headers, query, key
    if str(scheme.get("scheme", "")).lower() == "basic":
        headers["Authorization"] = "Basic " + base64.b64encode(credential.encode()).decode()
    else:
        headers["Authorization"] = f"Bearer {credential}"
    return headers, query, "Authorization"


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
    schema_ok: Optional[bool] = None  # None when the contract documents no schema for this response


class TestHarnessExecutor:
    """Executes declarative test cases safely and deterministically against target services.

    Use it as an async context manager to share one connection pool across many tests. Each
    executor has its own value for {{unique}}, so a rerun never repeats an earlier run's data.
    """
    __test__ = False

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 10.0,
        allowed_hosts: Optional[List[str]] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.allowed_hosts = allowed_hosts or settings.ALLOWED_TARGET_HOSTS
        self.nonce = uuid.uuid4().hex[:8]
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> "TestHarnessExecutor":
        self._client = httpx.AsyncClient(timeout=self.timeout_seconds)
        return self

    async def __aexit__(self, *_: Any) -> None:
        client, self._client = self._client, None
        if client:
            await client.aclose()

    def _validate_host_security(self, url: str) -> None:
        """Enforce SSRF guardrail checking host allowlist."""
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise TargetNotAllowed("Security violation: only http:// and https:// targets are allowed.")
        host = (parsed.hostname or "").lower()
        if host not in [h.lower() for h in self.allowed_hosts]:
            raise TargetNotAllowed(
                f"Security violation: Target host '{host}' is not in ALLOWED_TARGET_HOSTS ({self.allowed_hosts})."
            )
        if has_dot_segments(url):
            raise TargetNotAllowed("Security violation: target paths may not contain '.' or '..' segments.")
        if settings.DEMO_MODE:
            # The public demo shares one target (the sample API, whose admin password is public).
            # Requests must stay inside it, and its admin routes are off limits, so uploaded
            # specs can't use the agent to reach other local ports, this server's own API, or
            # the demo target's admin controls.
            relative = relative_to_target(url, settings.DEMO_TARGET_BASE_URL)
            if relative is None:
                raise TargetNotAllowed("Security violation: in the demo, tests can only target the bundled sample API.")
            if is_under(relative, "/admin"):
                raise TargetNotAllowed("Security violation: the demo target's admin routes can't be tested.")

    def check_target(self, endpoint_path: str) -> None:
        """Raise TargetNotAllowed if this endpoint may not be called at all."""
        self._validate_host_security(f"{self.base_url}{endpoint_path}")

    def _url(self, endpoint_path: str, path_params: Dict[str, Any]) -> str:
        path = endpoint_path
        for key, value in path_params.items():
            path = path.replace(f"{{{key}}}", urllib.parse.quote(str(value), safe=""))
        url = f"{self.base_url}{path}"
        self._validate_host_security(url)
        return url

    async def _send(self, method: str, url: str, headers: Dict[str, str], query: Dict[str, Any], body: Any) -> httpx.Response:
        kwargs: Dict[str, Any] = {"method": method, "url": url, "headers": headers, "params": query or None}
        if body is not None:
            kwargs["json"] = body
        if self._client is not None:
            return await self._client.request(**kwargs)
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            return await client.request(**kwargs)

    async def request(self, method: str, endpoint_path: str, path_params: Dict[str, Any], body: Any,
                      credential: Optional[str], security: Optional[List[Dict[str, Any]]]) -> Tuple[Optional[int], Any]:
        """A plain set-up request (find or create a resource): (status, parsed body), or (None, None)."""
        url = self._url(endpoint_path, path_params)
        headers, query, _ = apply_credentials({}, {}, credential, security)
        try:
            resp = await self._send(method, url, headers, query, body)
        except httpx.HTTPError:
            return None, None
        try:
            return resp.status_code, Redactor(credential).clean(resp.json())
        except ValueError:
            return resp.status_code, None

    async def execute_test(
        self,
        endpoint_path: str,
        http_method: str,
        test_case: GeneratedTestCaseItem,
        auth_token_override: Optional[str] = None,
        security: Optional[List[Dict[str, Any]]] = None,
        responses: Optional[Dict[str, Any]] = None,
        has_body: bool = False,
    ) -> ExecutionResultItem:
        """Execute a single test case and collect telemetry.

        `security` and `responses` come from the endpoint's contract. With `has_body`, an empty
        body is still sent (as {}), which matters when a test removes the only field.
        """
        method = http_method.upper()
        full_url = self._url(endpoint_path, render(test_case.path_params, self.nonce))
        query = render(test_case.query_params, self.nonce)
        body = render(test_case.request_body, self.nonce)
        sends_body = method in ("POST", "PUT", "PATCH") and (bool(body) or has_body)
        redactor = Redactor(auth_token_override)
        headers, query, secret_name = apply_credentials(
            render(test_case.request_headers, self.nonce), query, auth_token_override, security,
            expects_success=200 <= test_case.expected_status < 300,
        )

        # Request payload record (sanitized)
        request_record = {
            "method": method,
            "url": redactor.clean(full_url),
            "headers": {k: ("***" if k == secret_name or _is_sensitive_header(k) else redactor.clean(v)) for k, v in headers.items()},
            "query_params": {k: ("***" if k == secret_name else redactor.clean(v)) for k, v in query.items()},
            "body": redactor.clean(body),
        }

        def outcome(**kwargs: Any) -> ExecutionResultItem:
            return ExecutionResultItem(
                test_id_code=test_case.test_id_code,
                test_name=test_case.name,
                category=test_case.category,
                expected_status=test_case.expected_status,
                response_time_ms=(time.perf_counter() - start_time) * 1000.0,
                request_sent=request_record,
                **kwargs,
            )

        def unreachable(error_type: str, evidence: str, message: str) -> ExecutionResultItem:
            return outcome(actual_status=None, is_passed=False, assertion_evidence=[redactor.clean_message(evidence)],
                           error_type=error_type, error_message=redactor.clean_message(message))

        start_time = time.perf_counter()
        try:
            resp = await self._send(method, full_url, headers, query, body if sends_body else None)
            result = outcome(actual_status=resp.status_code, is_passed=False)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            return unreachable("connect_error", "Connection failed: Host unreachable or connection refused.",
                               f"Target connection failed: {exc}")
        except httpx.TimeoutException as exc:
            return unreachable("timeout", f"Request timed out after {self.timeout_seconds}s.", f"Request timed out: {exc}")
        except Exception as exc:
            return unreachable("execution_exception", f"Execution exception: {exc}", str(exc))

        self._judge(result, resp, test_case, responses or {}, redactor)
        return result

    @staticmethod
    def _judge(result: ExecutionResultItem, resp: httpx.Response, test_case: GeneratedTestCaseItem,
               responses: Dict[str, Any], redactor: Redactor) -> None:
        """Compare the response with the test's expectations and the contract, then store it without the credential."""
        try:
            body = resp.json()
        except ValueError:
            body = resp.text
        actual, expected = resp.status_code, test_case.expected_status
        checks = test_case.expected_response_checks or {}
        evidence = result.assertion_evidence
        problems: List[str] = []

        # Some invalid requests may be refused in more than one documented way (400 or 422).
        accepted = checks.get("accept_statuses")
        also_fine = isinstance(accepted, list) and actual in accepted
        status_ok = actual == expected or also_fine
        line = f"Status code check {'PASSED' if status_ok else 'FAILED'}: Received HTTP {actual} (expected {expected})"
        evidence.append(line + (f"; the contract also allows {actual} here" if also_fine and actual != expected else ""))
        if not status_ok:
            problems.append(f"Expected status {expected}, received {actual}")

        if checks.get("check_error_field_present"):
            if isinstance(body, dict) and any(k in body for k in ("error", "detail", "message")):
                evidence.append("Error field check PASSED: Response contains standard error field.")
            else:
                evidence.append("Error field check FAILED: Response does not contain 'error' or 'detail'.")
                problems.append("The response has no error message field")

        schema = checks.get("response_schema") if actual == expected else None
        if not (isinstance(schema, dict) and schema):
            documented = responses.get(str(actual))
            schema = documented.get("schema") if isinstance(documented, dict) and actual < 500 else None
        if status_ok and isinstance(schema, dict) and schema and resp.status_code != 204:
            mismatches = _describe(find_violations(body, schema, limit=50))
            result.schema_ok = not mismatches
            if mismatches:
                evidence.append("Response schema check FAILED: " + "; ".join(mismatches))
                problems.append("Response body violates the documented schema: " + "; ".join(mismatches))
            else:
                evidence.append("Response schema check PASSED: body matches the documented schema.")

        result.is_passed = not problems
        if problems:
            result.error_type = "assertion_error" if actual != 500 else "server_crash"
            result.error_message = redactor.clean_message("; ".join(problems))
        result.assertion_evidence = [redactor.clean_message(line) for line in evidence]
        result.response_headers = {k: ("***" if _is_sensitive_header(k) else redactor.clean(v)) for k, v in resp.headers.items()}
        result.response_body = redactor.clean(body) if len(resp.content) <= MAX_STORED_BODY_BYTES else {
            "truncated": f"{len(resp.content)} bytes, first 2,000 characters shown", "preview": redactor.clean(resp.text)[:2000]}
