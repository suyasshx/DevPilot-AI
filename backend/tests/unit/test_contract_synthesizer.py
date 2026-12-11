"""
Tests for the contract-grounded offline test generator and the response-schema checker.
"""

import json
import os

from app.agent.executor import schema_violations
from app.ingestion.openapi_parser import OpenAPIParser
from app.llm.contract_synthesizer import NO_AUTH_HEADER, extract_contract, synthesize_test_cases
from app.llm.prompts import build_generation_user_prompt
from app.schemas.test_case import GeneratedTestCaseItem

SPEC = os.path.join(os.path.dirname(__file__), "..", "..", "..", "sample-api", "openapi", "sample_ecommerce_spec.json")
ALL = ["positive", "negative", "boundary", "security", "regression"]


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
    cases = synthesize_test_cases(_contract("POST", "/orders"), ALL, "BUG-ORD-042")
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
