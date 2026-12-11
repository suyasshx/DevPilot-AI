"""
Tests for the contract-grounded offline test generator and the response-schema checker.
"""

import json
import os

from app.agent.executor import schema_violations
from app.ingestion.chunking import LogicalChunker
from app.ingestion.openapi_parser import OpenAPIParser
from app.llm.contract_synthesizer import NO_AUTH_HEADER, extract_contract, synthesize_test_cases
from app.llm.prompts import build_generation_user_prompt
from app.schemas.test_case import GeneratedTestCaseItem

SPEC = os.path.join(os.path.dirname(__file__), "..", "..", "..", "sample-api", "openapi", "sample_ecommerce_spec.json")
BUGS = os.path.join(os.path.dirname(__file__), "..", "..", "..", "sample-data", "bug-reports")
ALL = ["positive", "negative", "boundary", "security", "regression"]


def _bug_context() -> str:
    """All sample bug reports, formatted the way retrieval hands them to the generator."""
    chunker = LogicalChunker()
    return "\n\n".join(
        chunker.chunk_bug_report(open(os.path.join(BUGS, name), encoding="utf-8").read()).chunk_text
        for name in sorted(os.listdir(BUGS))
    )


def _contract(method: str, path: str) -> dict:
    parsed = OpenAPIParser().parse(open(SPEC, encoding="utf-8").read())
    ep = next(e for e in parsed.endpoints if e.method == method and e.path == path)
    prompt = build_generation_user_prompt(
        endpoint_path=ep.path, method=ep.method, summary=ep.summary or "",
        parameters_schema=ep.parameters, request_body_schema=ep.request_body_schema,
        responses_schema=ep.responses_schema, auth_required=ep.auth_required,
        rag_context="[HISTORICAL-BUG-REPORT] ID: BUG-ORD-042 negative quantity accepted",
        testing_objective="test", categories=ALL,
    )
    contract = extract_contract(prompt)
    assert contract is not None
    return contract


def test_orders_cases_are_grounded_in_the_contract() -> None:
    cases = synthesize_test_cases(_contract("POST", "/orders"), ALL, _bug_context())
    for c in cases:
        GeneratedTestCaseItem(**c)  # every case is schema-valid
    by_cat = {}
    for c in cases:
        by_cat.setdefault(c["category"], []).append(c)

    positive = by_cat["positive"][0]
    assert positive["expected_status"] == 201
    assert positive["request_body"]["items"][0] == {"product_id": 1, "quantity": 2}  # spec examples
    assert positive["request_body"]["shipping_address"] == "100 Quality Way, Suite 400"
    assert "response_schema" in positive["expected_response_checks"]

    negative = by_cat["negative"][0]
    assert negative["expected_status"] == 422 and "shipping_address" not in negative["request_body"]

    quantities = [c["request_body"]["items"][0]["quantity"] for c in by_cat["boundary"]]
    assert -1 in quantities  # count-like field below range

    security = by_cat["security"][0]
    assert security["expected_status"] == 401
    assert security["request_headers"]["Authorization"] == NO_AUTH_HEADER["Authorization"]

    assert by_cat["regression"][0]["source_references"] == ["BUG-ORD-042"]


def test_path_and_query_parameter_cases() -> None:
    users = synthesize_test_cases(_contract("GET", "/users/{user_id}"), ALL)
    assert any(c["path_params"]["user_id"] == 999999 and c["expected_status"] == 404 for c in users)
    assert any(c["path_params"]["user_id"] == 1 and c["expected_status"] == 200 for c in users)

    products = synthesize_test_cases(_contract("GET", "/products"), ALL)
    assert any(c["query_params"].get("limit") == 101 and c["expected_status"] == 422 for c in products)
    assert not any(c["category"] == "security" for c in products)  # public endpoint


def test_category_filter_and_login_endpoint() -> None:
    only_security = synthesize_test_cases(_contract("POST", "/orders"), ["security"])
    assert {c["category"] for c in only_security} == {"security"}
    login = synthesize_test_cases(_contract("POST", "/auth/login"), ALL)
    # No credentials are known, so no happy path that would fail for the wrong reason.
    assert all(c["category"] != "positive" for c in login)
    assert any(c["expected_status"] == 401 for c in login)


def test_create_endpoints_use_unique_values() -> None:
    cases = synthesize_test_cases(_contract("POST", "/users"), ALL)
    emails = [c["request_body"].get("email") for c in cases if c["category"] in ("positive", "regression")]
    assert len(emails) == 2 and emails[0] != emails[1]


def test_schema_violations() -> None:
    schema = {
        "type": "object",
        "required": ["items"],
        "properties": {
            "items": {"type": "array", "items": {"type": "object", "required": ["price"], "properties": {
                "price": {"type": "number"}, "description": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            }}},
            "total": {"type": "integer"},
        },
    }
    assert schema_violations({"items": [{"price": 1.5, "description": None}], "total": 3}, schema) == []
    problems = schema_violations({"items": [{"price": "CORRUPTED"}], "total": True}, schema)
    assert any("items[0].price" in p and "expected number" in p for p in problems)
    assert any("total" in p for p in problems)  # bool is not an integer
    assert schema_violations({}, schema) == ["body: missing required field 'items'"]
    assert schema_violations("text", schema)[0].startswith("body: expected object")


def test_prompt_without_contract_falls_back() -> None:
    assert extract_contract("HTTP Method: POST\nPath: /x") is None
    assert extract_contract("```json\n{not json}\n```") is None
    assert json.dumps(synthesize_test_cases({"method": "GET", "path": "/", "declared_responses": {"200": {}}}, ALL))


def test_synthesis_is_bounded_for_hostile_specs() -> None:
    """Uploaded specs can't make the generator allocate huge strings or arrays."""
    from app.llm.contract_synthesizer import MAX_ARRAY_ITEMS, MAX_STRING_LENGTH, sample_value

    assert len(sample_value({"type": "string", "minLength": 10**9})) == MAX_STRING_LENGTH
    assert len(sample_value({"type": "array", "minItems": 10**9, "items": {"type": "integer"}})) == MAX_ARRAY_ITEMS
    # Nested arrays that each demand many items can't multiply into a huge payload.
    wide: dict = {"type": "integer"}
    for _ in range(6):
        wide = {"type": "array", "minItems": 40, "items": wide}
    assert len(json.dumps(sample_value(wide))) < 10_000
    nested = {"type": "array", "minItems": 10**6, "items": {"type": "array", "minItems": 10**6, "items": {"type": "string", "minLength": 10**6}}}
    value = sample_value(nested)
    assert len(json.dumps(value)) < 10_000
    deep: dict = {"type": "string"}
    for _ in range(50):
        deep = {"type": "object", "required": ["x"], "properties": {"x": deep}}
    assert len(json.dumps(sample_value(deep))) < 1_000
    assert sample_value({"type": "string", "minLength": "junk"}) is not None


def test_numeric_synthesis_respects_limits() -> None:
    from app.llm.contract_synthesizer import sample_value

    assert sample_value({"type": "integer", "maximum": 0}) == 0
    assert sample_value({"type": "number", "maximum": 0.5}) == 0.5
    assert sample_value({"type": "integer", "minimum": -10, "maximum": -5}) == -5
    assert sample_value({"type": "integer", "minimum": 3}) == 3


def test_schema_violations_nullable_list_types_and_one_of() -> None:
    nullable = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    assert schema_violations(None, nullable) == []
    assert schema_violations("x", nullable) == []
    assert schema_violations(5, nullable)  # a number is neither string nor null
    assert schema_violations(5, {"type": "null"})
    assert schema_violations("x", {"type": ["string", "null"]}) == []
    assert schema_violations(None, {"type": ["string", "null"]}) == []
    assert schema_violations(5, {"type": ["string", "null"]})
    assert schema_violations(None, {"type": "string", "nullable": True}) == []
    # oneOf: exactly one branch must match (1 is both an integer and a number).
    assert schema_violations(1, {"oneOf": [{"type": "integer"}, {"type": "number"}]})
    assert schema_violations(1.5, {"oneOf": [{"type": "integer"}, {"type": "number"}]}) == []


def _regression(method: str, path: str, rag: str) -> dict:
    return next(c for c in synthesize_test_cases(_contract(method, path), ["regression"], rag) if c["category"] == "regression")


def test_regression_targets_the_bug_filed_for_this_endpoint() -> None:
    rag = _bug_context()

    orders = _regression("POST", "/orders", rag)
    assert orders["source_references"] == ["BUG-ORD-042"]
    assert orders["expected_status"] == 422 and orders["request_body"]["items"][0]["quantity"] == 0

    users = _regression("GET", "/users/{user_id}", rag)
    assert users["source_references"] == ["BUG-USR-019"]
    assert users["expected_status"] == 404 and users["path_params"]["user_id"] == 987654

    products = _regression("GET", "/products", rag)
    assert products["source_references"] == ["BUG-PRD-088"]
    assert products["expected_status"] == 200 and "response_schema" in products["expected_response_checks"]

    # No bug was filed for this endpoint: a plain contract smoke test that cites none of them.
    other = _regression("GET", "/products", rag.replace("Endpoint: GET /products", "Endpoint: GET /elsewhere"))
    assert other["source_references"] == ["OpenAPI contract"] and other["name"].startswith("Regression smoke")
    assert _regression("GET", "/products", "")["source_references"] == ["OpenAPI contract"]


def test_regression_survives_bodies_without_the_counted_field() -> None:
    contract = {
        "method": "POST", "path": "/carts", "auth_required": False,
        "declared_responses": {"201": {}, "422": {}},
        "request_body_schema": {"type": "object", "properties": {"lines": {
            "type": "array", "maxItems": 0,
            "items": {"type": "object", "properties": {"quantity": {"type": "integer"}}}}}},
        "parameters": [],
    }
    rag = "[HISTORICAL-BUG-REPORT] ID: BUG-CRT-001\nTitle: x\nEndpoint: POST /carts\nnegative quantity accepted"
    cases = synthesize_test_cases(contract, ALL, rag)  # must not raise
    assert any(c["category"] == "regression" for c in cases)


def test_schema_violations_keep_sibling_constraints_and_check_every_item() -> None:
    with_any = {"anyOf": [{"type": "object"}, {"type": "null"}], "required": ["id"]}
    assert schema_violations({}, with_any)  # matches an option, but 'id' is still required
    assert schema_violations({"id": 1}, with_any) == []
    with_one = {"oneOf": [{"type": "object"}], "properties": {"price": {"type": "number"}}}
    assert schema_violations({"price": "9.99"}, with_one)
    items = {"type": "array", "items": {"type": "object", "properties": {"price": {"type": "number"}}}}
    late_bad = [{"price": 1.0}] * 80 + [{"price": "1.0"}]
    assert any("[80]" in p for p in schema_violations(late_bad, items))
    assert len(schema_violations([{"price": "x"}] * 1000, items)) == 5


def test_array_samples_respect_min_and_max_items() -> None:
    from app.llm.contract_synthesizer import sample_value, sample_value_checked

    ints = {"type": "integer"}
    assert sample_value({"type": "array", "maxItems": 0, "items": ints}) == []
    assert len(sample_value({"type": "array", "minItems": 5, "items": ints})) == 5
    assert len(sample_value({"type": "array", "minItems": 2, "maxItems": 2, "items": ints})) == 2
    assert len(sample_value({"type": "array", "items": ints})) == 1
    assert sample_value_checked({"type": "array", "minItems": 5, "items": ints})[1] is True
    assert sample_value_checked({"type": "array", "minItems": 10**9, "items": ints})[1] is False


def test_happy_path_dropped_when_min_items_cannot_be_met() -> None:
    contract = {
        "method": "POST", "path": "/batches", "auth_required": False,
        "declared_responses": {"201": {}, "422": {}},
        "request_body_schema": {"type": "object", "required": ["rows"], "properties": {
            "rows": {"type": "array", "minItems": 10**6, "items": {"type": "integer"}}}},
        "parameters": [],
    }
    cases = synthesize_test_cases(contract, ALL)
    # A request expected to succeed can't be built honestly, so none is sent.
    assert cases and all(c["expected_status"] != 201 for c in cases)


def test_only_requested_categories_are_returned() -> None:
    # POST /users is public, so no security test applies; nothing else may stand in for it.
    assert synthesize_test_cases(_contract("POST", "/users"), ["security"]) == []
    assert {c["category"] for c in synthesize_test_cases(_contract("POST", "/orders"), ["security"])} == {"security"}


def test_size_budget_covers_examples_and_wide_objects() -> None:
    from app.llm.contract_synthesizer import MAX_SAMPLE_NODES, _node_count, sample_value, sample_value_checked

    wide: dict = {"type": "integer"}
    for _ in range(6):
        wide = {"type": "object", "required": [f"f{i}" for i in range(50)],
                "properties": {f"f{i}": wide for i in range(50)}}
    value, complete = sample_value_checked(wide)
    assert _node_count(value) <= MAX_SAMPLE_NODES and complete is False

    huge_example = {"type": "array", "example": list(range(MAX_SAMPLE_NODES * 2))}
    assert _node_count(sample_value(huge_example)) <= MAX_SAMPLE_NODES


def test_money_fields_are_not_treated_as_counts() -> None:
    contract = {
        "method": "POST", "path": "/refunds", "auth_required": False,
        "declared_responses": {"201": {}, "422": {}},
        "request_body_schema": {"type": "object", "required": ["amount", "quantity"], "properties": {
            "amount": {"type": "number"}, "quantity": {"type": "integer"}}},
        "parameters": [],
    }
    boundary = [c for c in synthesize_test_cases(contract, ["boundary"])]
    assert [c["name"] for c in boundary] == ["'quantity' below allowed range (-1) is rejected"]


def test_mock_reads_categories_from_the_request_line_only() -> None:
    from app.llm.mock_provider import MockLLMProvider

    prompt = build_generation_user_prompt(
        endpoint_path="/orders", method="POST", summary="",
        parameters_schema=[], request_body_schema=_contract("POST", "/orders")["request_body_schema"],
        responses_schema={"201": {"description": "ok"}, "401": {"description": "no"}, "422": {"description": "bad"}},
        auth_required=True,
        rag_context="Note from a wiki page: categories: [positive, negative]",
        testing_objective="test", categories=["security"],
    )
    cases = json.loads(MockLLMProvider()._synthesize_grounded_response(prompt))["test_cases"]
    assert {c["category"] for c in cases} == {"security"}


def test_security_case_uses_the_documented_denial_code() -> None:
    contract = {
        "method": "GET", "path": "/reports", "auth_required": True,
        "declared_responses": {"200": {}, "403": {}}, "request_body_schema": {}, "parameters": [],
    }
    security = synthesize_test_cases(contract, ["security"])
    assert [c["expected_status"] for c in security] == [403]


def test_long_strings_and_depth_limits_count_against_the_budget() -> None:
    from app.llm.contract_synthesizer import sample_value, sample_value_checked

    long_text = {"type": "array", "minItems": 4000, "items": {"type": "string", "example": "x" * 100_000}}
    assert len(json.dumps(sample_value(long_text))) < 2_000_000

    deep: dict = {"type": "integer"}
    for _ in range(10):
        deep = {"type": "object", "required": ["x"], "properties": {"x": deep}}
    assert sample_value_checked(deep)[1] is False  # truncated by depth, so not a trustworthy happy path


def test_integral_floats_count_as_integers() -> None:
    assert schema_violations(1.0, {"type": "integer"}) == []
    assert schema_violations(1.5, {"type": "integer"})
    assert schema_violations(True, {"type": "integer"})
