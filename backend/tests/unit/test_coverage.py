"""Contract coverage: which rules exist, which tests check them, and filling the gaps."""

import pytest

from app.validation.coverage import (
    contract_from_meta, fill_gaps, list_rules, measure, request_violations, rules_exercised, unsupported_body,
)

ALL = ["positive", "negative", "boundary", "security", "regression"]


def _contract(**changes):
    return contract_from_meta({
        "path": "/items", "method": "POST", "auth_required": True, "parameters_schema": [],
        "request_body_schema": {
            "type": "object", "required": ["name", "size"], "_required": True,
            "properties": {
                "name": {"type": "string", "minLength": 2, "maxLength": 10, "example": "chair"},
                "size": {"type": "integer", "minimum": 1, "maximum": 9, "example": 3},
                "tags": {"type": "array", "maxItems": 2, "uniqueItems": True, "items": {"type": "string", "enum": ["a", "b", "c"]}},
            },
        },
        "responses_schema": {"201": {"schema": {"type": "object"}}, "401": {}, "409": {}, "422": {}},
        **changes,
    })


def _case(body, expected=422, headers=None):
    return {"request_body": body, "expected_status": expected, "request_headers": headers or {}}


def test_a_request_counts_only_when_one_thing_is_wrong() -> None:
    contract = _contract()
    assert "body.size:minimum" in rules_exercised(contract, _case({"name": "chair", "size": 0}))
    both_wrong = rules_exercised(contract, _case({"name": "c", "size": 0}))
    assert not any(r.startswith("body") for r in both_wrong)  # a 422 wouldn't say which rule was enforced
    assert "body:required:size" in rules_exercised(contract, _case({"name": "chair"}))


def test_requests_on_the_limit_are_their_own_rule() -> None:
    hits = rules_exercised(_contract(), _case({"name": "chair", "size": 9}, expected=201))
    assert "body.size:maximum:allowed" in hits and "body.size:minimum:allowed" not in hits


def test_auth_rules() -> None:
    good = {"name": "chair", "size": 3}
    assert "auth:missing" in rules_exercised(_contract(), _case(good, 401, {"Authorization": ""}))
    assert "auth:invalid" in rules_exercised(_contract(), _case(good, 401, {"Authorization": "{{INVALID}}"}))
    # A broken body could be what was refused, so this proves nothing about credentials.
    assert "auth:missing" not in rules_exercised(_contract(), _case({}, 401, {"Authorization": ""}))


def test_gaps_are_filled_until_every_rule_is_checked() -> None:
    contract = _contract()
    cases, unreachable = fill_gaps(contract, [], ALL)
    covered = set().union(*(rules_exercised(contract, c) for c in cases))
    assert unreachable == {}
    assert {r.id for r in list_rules(contract) if not r.reason} <= covered
    for case in cases:
        broken = request_violations(contract, case)
        assert len(broken) == (0 if case["expected_status"] in (201, 401, 409) else 1), case["name"]


def test_existing_tests_are_not_repeated() -> None:
    contract = _contract()
    everything, _ = fill_gaps(contract, [], ALL)
    assert fill_gaps(contract, everything, ALL)[0] == []


def test_duplicate_request_reuses_an_earlier_successful_one() -> None:
    cases, _ = fill_gaps(_contract(), [], ALL)
    conflict = next(c for c in cases if c["expected_status"] == 409)
    success = next(c for c in cases if c["expected_status"] == 201)
    assert conflict["request_body"] == success["request_body"]
    assert cases.index(conflict) > cases.index(success)


def test_unwanted_types_and_untestable_rules_are_explained() -> None:
    cases, unreachable = fill_gaps(_contract(), [], ["security"])
    assert {c["category"] for c in cases} == {"security"}
    assert unreachable["body.size:minimum"] == "test type turned off"

    quiet = _contract(responses_schema={"201": {}})  # never says how invalid input is answered
    assert all(r.reason for r in list_rules(quiet) if r.group == "input")


def test_400_and_422_are_both_accepted_when_both_are_documented() -> None:
    contract = _contract(responses_schema={"201": {}, "400": {}, "422": {}})
    case = next(c for c in fill_gaps(contract, [], ALL)[0] if c["name"].startswith("'size' above"))
    assert case["expected_status"] == 422 and case["expected_response_checks"]["accept_statuses"] == [400]


def test_measure_reports_tested_broken_and_untested() -> None:
    contract = _contract()
    cases = [_case({"name": "chair", "size": 0}), _case({"name": "chair", "size": 10}), _case({"name": "chair", "size": 3}, 201)]
    results = [
        {"actual_status": 422, "is_passed": True},
        {"actual_status": 201, "is_passed": False},
        {"actual_status": None, "is_passed": False},  # never reached the API
    ]
    report = measure(contract, cases, results)
    state = {r["id"]: r["state"] for r in report["rules"]}
    assert state["body.size:minimum"] == "tested"
    assert state["body.size:maximum"] == "broken"
    assert state["body.name:minLength"] == "untested"
    assert report["tested"] == sum(s != "untested" for s in state.values())
    assert report["broken"] == 1


def test_file_uploads_are_reported_as_unsupported() -> None:
    contract = _contract(request_body_schema={"_media_type": "multipart/form-data"})
    assert unsupported_body(contract) == "multipart/form-data"
    cases, _ = fill_gaps(contract, [], ALL)
    assert all(c["expected_status"] != 201 for c in cases)
    assert "multipart/form-data" in next(r.reason for r in list_rules(contract) if r.id == "status:201")


@pytest.mark.parametrize("path_schema, malformed", [
    ({"type": "integer"}, "not-a-number"), ({"type": "string", "format": "uuid"}, "not-a-uuid"),
])
def test_path_ids(path_schema, malformed) -> None:
    contract = contract_from_meta({
        "path": "/items/{item_id}", "method": "GET",
        "parameters_schema": [{"name": "item_id", "in": "path", "required": True, "schema": path_schema}],
        "responses_schema": {"200": {}, "404": {}, "422": {}},
    })
    cases, _ = fill_gaps(contract, [], ALL)
    by_status = {c["expected_status"]: c for c in cases}
    assert by_status[422]["path_params"]["item_id"] == malformed
    assert by_status[422]["expected_response_checks"]["accept_statuses"] == [404]
    assert request_violations(contract, by_status[404]) == []


def test_a_wrong_body_breaks_the_response_rule_only() -> None:
    contract = _contract()
    case = _case({"name": "chair", "size": 9}, 201)
    report = measure(contract, [case], [{"actual_status": 201, "is_passed": False, "schema_ok": False}])
    broken = [r["id"] for r in report["rules"] if r["state"] == "broken"]
    assert broken == ["response:201"]


def test_boundary_strings_are_new_on_every_run() -> None:
    from app.core.placeholders import render

    cases, _ = fill_gaps(_contract(), [], ["boundary"])
    name = next(c for c in cases if "smallest" in c["name"])["request_body"]["name"]
    values = {render(name, f"nonce{i}") for i in range(20)}
    assert {len(v) for v in values} == {2} and len(values) > 10
