"""The workflow against a live API: repair, fallbacks, real IDs, credentials and read-back checks."""

import json

import httpx
import pytest

from app.agent.executor import TargetNotAllowed, TestHarnessExecutor, apply_credentials
from app.agent.graph import run_qa_agent_workflow
from app.agent.metrics import compute, unique_codes
from app.agent.resources import ResourceResolver
from app.llm.base import LLMProviderError
from app.llm.mock_provider import MockLLMProvider
from app.schemas.test_case import GeneratedTestCaseItem

ALL = ["positive", "negative", "boundary", "security", "regression"]


async def _run(hotel, method, path, provider=None, **state):
    initial = {
        "project_id": "p", "endpoint_id": "e", "target_base_url": hotel.url, "endpoint_meta": hotel.meta(method, path),
        "api_endpoints": hotel.endpoints, "auth_token_override": hotel.api.TOKEN, "categories": ALL, **state,
    }
    return await run_qa_agent_workflow(initial, provider=provider)


def _reply(*cases):
    return json.dumps({"test_cases": [{"description": "d", "category": "negative", "name": c["test_id_code"], **c} for c in cases]})


# --- Self-repair ---------------------------------------------------------------------------------

async def test_repair_sends_the_errors_back_and_keeps_good_tests(hotel) -> None:
    good = {"test_id_code": "TC-GOOD", "path_params": {"room_id": "R999"}, "expected_status": 404}
    bad = {"test_id_code": "TC-BAD", "path_params": {"room_id": "R101"}, "expected_status": 777}
    fixed = {**bad, "expected_status": 200, "category": "positive"}
    model = MockLLMProvider(custom_responses=[_reply(good, bad), _reply(fixed)])

    state = await _run(hotel, "GET", "/rooms/{room_id}", provider=model)

    second_prompt = model.call_history[1]["user_prompt"]
    assert "TC-BAD: Invalid HTTP status code: 777" in second_prompt
    assert "TC-GOOD:" not in second_prompt
    assert '"path": "/rooms/{room_id}"' in second_prompt  # the contract is still there to correct against
    ran = [r["test_id_code"] for r in state["execution_results"]]
    assert ran[:2] == ["TC-GOOD", "TC-BAD"]
    assert state["repair_attempts"] == 1 and state["metrics"]["rejected_tests"] == 0


async def test_tests_that_stay_wrong_are_rejected_not_reported_as_bugs(hotel) -> None:
    bad = _reply({"test_id_code": "TC-BAD", "path_params": {"room_id": "R101"}, "expected_status": 777})
    state = await _run(hotel, "GET", "/rooms/{room_id}", provider=MockLLMProvider(custom_responses=[bad, bad, bad]))
    metrics = state["metrics"]
    assert metrics["rejected_tests"] == 1 and metrics["structural_validity_rate"] < 100
    assert metrics["passed_tests"] == metrics["total_tests"] > 0


@pytest.mark.parametrize("junk", ["Sorry, I can't help with that.", '{"test_cases": [{"name": "cut o', "[]", '{"test_cases": ["x", 5]}'])
async def test_unusable_answers_fall_back_to_the_contract(hotel, junk) -> None:
    state = await _run(hotel, "GET", "/rooms/{room_id}", provider=MockLLMProvider(custom_responses=[junk] * 3))
    assert state["repair_attempts"] == 2
    assert state["metrics"]["coverage"]["percent"] == 100.0
    assert state["metrics"]["pass_rate"] == 100.0


async def test_provider_outage_does_not_stop_the_run(hotel) -> None:
    class Down(MockLLMProvider):
        async def generate_completion(self, *args, **kwargs):
            self.attempt_counter += 1
            raise LLMProviderError("secret upstream detail")

    model = Down()
    state = await _run(hotel, "GET", "/rooms/{room_id}", provider=model)
    assert model.attempt_counter == 1  # no point asking again
    assert state["metrics"]["total_tests"] > 0
    assert not any("secret" in line for line in state["execution_logs"])


async def test_model_tests_get_the_real_token_and_a_schema_check(hotel) -> None:
    """A model can only write "Bearer {{TOKEN}}" or make one up, and doesn't know the response schema."""
    cases = _reply(*[
        {"test_id_code": f"TC-{i}", "category": "positive", "path_params": {"guest_id": hotel.api.GUEST_ID},
         "request_headers": {"Authorization": value}, "expected_status": 200}
        for i, value in enumerate(["Bearer {{TOKEN}}", "Bearer valid_token_here"])
    ])
    hotel.api.reset("internal_field_leaked")
    state = await _run(hotel, "GET", "/guests/{guest_id}", provider=MockLLMProvider(custom_responses=[cases]))
    first_two = state["execution_results"][:2]
    assert [r["actual_status"] for r in first_two] == [200, 200]
    assert all("password_hash: undocumented field" in r["error_message"] for r in first_two)


# --- Real IDs --------------------------------------------------------------------------------------

async def test_ids_come_from_resources_the_agent_creates(hotel) -> None:
    state = await _run(hotel, "GET", "/bookings/{booking_id}")
    assert any(line.startswith("[SETUP] Created a booking") for line in state["execution_logs"])
    assert state["metrics"]["pass_rate"] == 100.0


async def test_nothing_is_deleted_that_the_agent_did_not_create(hotel) -> None:
    status = httpx.post(f"{hotel.url}/bookings", headers={"Authorization": f"Bearer {hotel.api.TOKEN}"}, json={
        "guest_id": hotel.api.GUEST_ID, "room_id": "R102", "check_in": "2031-01-01", "nights": 1, "guests": 1})
    mine = status.json()["id"]
    await _run(hotel, "DELETE", "/bookings/{booking_id}", path_params={"booking_id": mine})
    assert mine in hotel.api.bookings


async def test_tests_without_a_usable_id_are_skipped_with_a_reason(hotel) -> None:
    alone = [hotel.meta("GET", "/bookings/{booking_id}")]
    state = await _run(hotel, "GET", "/bookings/{booking_id}", api_endpoints=alone)
    assert {s["reason"] for s in state["metrics"]["skipped_tests"]} == {"no existing booking to test with"}
    assert state["metrics"]["pass_rate"] == 100.0  # nothing blamed on the API


async def test_read_only_never_creates_anything(hotel) -> None:
    before = (len(hotel.api.guests), len(hotel.api.bookings))
    await _run(hotel, "GET", "/bookings/{booking_id}", read_only=True)
    assert (len(hotel.api.guests), len(hotel.api.bookings)) == before
    with pytest.raises(ValueError, match="read-only"):
        await _run(hotel, "POST", "/guests", read_only=True)


async def test_body_references_are_filled_in(hotel) -> None:
    schema = {"type": "object", "properties": {"guest_id": {"type": "string", "format": "uuid"}}}
    async with TestHarnessExecutor(hotel.url) as executor:
        resolver = ResourceResolver(executor, hotel.endpoints, hotel.api.TOKEN)
        body, reason = await resolver._fill_references({"guest_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6"}, schema, "body", set(), 0)
    assert reason == "" and body["guest_id"] in hotel.api.guests


async def test_documented_refusals_are_inconclusive_but_invalid_is_a_bug(hotel) -> None:
    """404 for a made-up guest says nothing about the API. 422 for a valid request does."""
    unknown = {**hotel.meta("POST", "/bookings")}
    body = {"guest_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6", "room_id": "R101", "check_in": "2030-05-01", "nights": 1, "guests": 1}
    reply = _reply({"test_id_code": "TC-UNKNOWN", "category": "positive", "request_body": body, "expected_status": 201})
    state = await _run(hotel, "POST", "/bookings", provider=MockLLMProvider(custom_responses=[reply]), endpoint_meta=unknown)
    assert "404, which the contract documents" in state["metrics"]["skipped_tests"][0]["reason"]
    assert state["metrics"]["pass_rate"] == 100.0

    hotel.api.reset("guests_max_off_by_one")
    state = await _run(hotel, "POST", "/bookings")
    assert [r["test_name"] for r in state["execution_results"] if not r["is_passed"]] == ["The largest documented values are accepted"]


async def test_a_refused_credential_is_reported_as_that(hotel) -> None:
    state = await _run(hotel, "GET", "/guests/{guest_id}", path_params={"guest_id": hotel.api.GUEST_ID}, auth_token_override="expired")
    assert {s["reason"] for s in state["metrics"]["skipped_tests"]} == {"the API refused the credential (401)"}


# --- Second look -------------------------------------------------------------------------------------

@pytest.mark.parametrize("bug, method, path, words", [
    ("patch_not_saved", "PATCH", "/bookings/{booking_id}", "reads back as"),
    ("delete_does_nothing", "DELETE", "/bookings/{booking_id}", "still there"),
    ("wrong_guest_returned", "GET", "/guests/{guest_id}", "asked for"),
])
async def test_untrue_responses_are_caught(hotel, bug, method, path, words) -> None:
    assert (await _run(hotel, method, path))["metrics"]["pass_rate"] == 100.0
    hotel.api.reset(bug)
    state = await _run(hotel, method, path)
    assert any(words in (r["error_message"] or "") for r in state["execution_results"])
    assert state["metrics"]["taxonomy_breakdown"]["contract_violation"] >= 1


# --- Credentials ---------------------------------------------------------------------------------------

API_KEY = [{"type": "apiKey", "in": "header", "name": "X-Key"}]


@pytest.mark.parametrize("security, credential, headers, query", [
    ([], "t", {"Authorization": "Bearer t"}, {}),
    ([{"type": "http", "scheme": "basic"}], "user:pass", {"Authorization": "Basic dXNlcjpwYXNz"}, {}),
    (API_KEY, "t", {"X-Key": "t"}, {}),
    ([{"type": "apiKey", "in": "query", "name": "key"}], "t", {}, {"key": "t"}),
    ([{"type": "apiKey", "in": "cookie", "name": "sid"}], "t", {"Cookie": "sid=t"}, {}),
    ([{"type": "oauth2"}], "t", {"Authorization": "Bearer t"}, {}),
])
def test_credentials_go_where_the_contract_says(security, credential, headers, query) -> None:
    assert apply_credentials({}, {}, credential, security)[:2] == (headers, query)


def test_missing_and_invalid_credentials() -> None:
    assert apply_credentials({"Authorization": ""}, {}, "t", API_KEY)[0] == {}
    assert apply_credentials({"Authorization": "{{INVALID}}"}, {}, "t", API_KEY)[0] == {"X-Key": "invalid-credential"}
    assert apply_credentials({"authorization": "Bearer other"}, {}, "t")[0] == {"authorization": "Bearer other"}  # on purpose


async def test_query_credentials_are_masked_in_the_evidence(hotel) -> None:
    case = GeneratedTestCaseItem(test_id_code="T", name="n", description="d", category="positive", expected_status=200)
    result = await TestHarnessExecutor(hotel.url).execute_test(
        "/rooms", "GET", case, "s3cret", security=[{"type": "apiKey", "in": "query", "name": "key"}])
    assert result.request_sent["query_params"] == {"key": "***"} and "s3cret" not in json.dumps(result.request_sent)


@pytest.mark.parametrize("name", ["X-Subscription-Key", "X-Access-Key", "Ocp-Apim-Subscription-Key", "Whatever"])
async def test_header_credentials_are_masked_whatever_the_header_is_called(hotel, name) -> None:
    case = GeneratedTestCaseItem(test_id_code="T", name="n", description="d", category="positive", expected_status=200)
    result = await TestHarnessExecutor(hotel.url).execute_test(
        "/rooms", "GET", case, "s3cret-key-value", security=[{"type": "apiKey", "in": "header", "name": name}])
    assert result.request_sent["headers"][name] == "***"
    assert "s3cret-key-value" not in json.dumps(vars(result))


async def test_a_credential_the_api_repeats_is_not_stored() -> None:
    """Some APIs quote the key in their answer, for example "Invalid key abc123"."""
    def answer(request: httpx.Request) -> httpx.Response:
        key = request.headers["X-Key"]
        return httpx.Response(200, headers={"X-Echo": key}, json={"note": f"hello {key}", "count": key, "list": [{key: 1}]})

    executor = TestHarnessExecutor("http://localhost")
    executor._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    case = GeneratedTestCaseItem(test_id_code="T", name="n", description="d", category="positive", expected_status=200)
    schema = {"200": {"schema": {"type": "object", "properties": {"count": {"type": "integer"}}}}}
    result = await executor.execute_test("/x", "GET", case, "s3cret-key-value", security=API_KEY, responses=schema)
    assert result.schema_ok is False  # the check still sees the real response
    assert "s3cret-key-value" not in json.dumps(vars(result))


async def test_values_in_paths_cannot_change_the_route(hotel) -> None:
    executor = TestHarnessExecutor(hotel.url)
    assert executor._url("/rooms/{id}", {"id": "a/b?c"}).endswith("/rooms/a%2Fb%3Fc")
    with pytest.raises(TargetNotAllowed):
        executor._url("/rooms/{id}", {"id": ".."})


# --- Metrics --------------------------------------------------------------------------------------------

def test_metrics_add_up() -> None:
    m = compute(["none", "none", "contract_violation", "execution_error"], [1.0, 2.0, 3.0, 10.0], rejected=1)
    assert (m["passed_tests"], m["failed_tests"], m["error_tests"]) == (2, 1, 1)
    assert m["contract_compliance_rate"] == 75.0 and m["structural_validity_rate"] == 80.0 and m["p95_latency_ms"] == 10.0
    assert compute([], [])["pass_rate"] == 0.0


def test_test_ids_are_unique_across_endpoints() -> None:
    first, used = unique_codes([{"test_id_code": "TC-1"}, {"test_id_code": "TC-1"}])
    second, _ = unique_codes([{"test_id_code": "TC-1"}], used)
    assert [c["test_id_code"] for c in first + second] == ["TC-1", "TC-1-2", "TC-1-3"]
