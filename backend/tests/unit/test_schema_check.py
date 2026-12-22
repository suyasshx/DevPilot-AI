"""Schema checks: every keyword, readable messages, and hostile input."""

import time

import pytest

from app.validation.patterns import pattern_sample
from app.validation.schema_check import find_violations, matches_pattern, schema_violations


@pytest.mark.parametrize(
    "schema, good, bad, keyword",
    [
        ({"type": "integer", "minimum": 1}, 1, 0, "minimum"),
        ({"type": "integer", "maximum": 5}, 5, 6, "maximum"),
        ({"type": "number", "exclusiveMinimum": 0}, 0.1, 0, "exclusiveMinimum"),
        ({"type": "number", "minimum": 0, "exclusiveMinimum": True}, 1, 0, "exclusiveMinimum"),  # OpenAPI 3.0 spelling
        ({"type": "string", "minLength": 2}, "ab", "a", "minLength"),
        ({"type": "string", "maxLength": 2}, "ab", "abc", "maxLength"),
        ({"type": "string", "pattern": "^R[0-9]{3}$"}, "R101", "R1", "pattern"),
        ({"type": "string", "format": "email"}, "a@b.co", "a@b", "format"),
        ({"type": "string", "format": "uuid"}, "3fa85f64-5717-4562-b3fc-2c963f66afa6", "3fa85f64", "format"),
        ({"type": "string", "format": "date"}, "2030-02-28", "2030-02-30", "format"),
        ({"type": "string", "format": "date-time"}, "2030-02-28T10:00:00Z", "28/02/2030 10:00", "format"),
        ({"type": "string", "enum": ["a", "b"]}, "a", "c", "enum"),
        ({"type": "array", "minItems": 1}, [1], [], "minItems"),
        ({"type": "array", "maxItems": 1}, [1], [1, 2], "maxItems"),
        ({"type": "array", "uniqueItems": True}, [{"a": 1}, {"a": 2}], [{"a": 1}, {"a": 1}], "uniqueItems"),
        ({"type": "object", "properties": {"a": {}}, "additionalProperties": False}, {"a": 1}, {"b": 1}, "additionalProperties"),
        ({"allOf": [{"required": ["a"]}, {"required": ["b"]}]}, {"a": 1, "b": 1}, {"a": 1}, "required"),
        ({"const": "x"}, "x", "y", "const"),
    ],
)
def test_each_keyword(schema, good, bad, keyword) -> None:
    assert find_violations(good, schema) == []
    assert [v.keyword for v in find_violations(bad, schema)] == [keyword]


def test_messages_name_the_field_and_unknown_formats_are_left_alone() -> None:
    schema = {"type": "object", "properties": {"items": {"type": "array", "items": {"properties": {"price": {"minimum": 0}}}}}}
    assert schema_violations({"items": [{"price": 1}, {"price": -2}]}, schema) == ["body.items[1].price: must be at least 0, got -2"]
    assert schema_violations("anything", {"type": "string", "format": "made-up"}) == []


def test_slow_patterns_are_given_up_on() -> None:
    started = time.perf_counter()
    assert matches_pattern("a" * 5000 + "!", r"^(a|a)*$") is None or matches_pattern("a" * 5000 + "!", r"^(a|a)*$") is False
    assert matches_pattern("x", "(") is None  # not a valid pattern
    assert matches_pattern("x", "a" * 1000) is None  # too long to try
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("pattern", [
    r"^\+[1-9][0-9]{7,14}$", r"^(user|admin)$", r"^[A-Z]{2}-\d{4}(-[a-z]+)?$", r"^[^\s@]+$", r"\w+", r"^#?[0-9a-fA-F]{6}$",
])
def test_pattern_samples_match(pattern) -> None:
    for last in (False, True):
        sample = pattern_sample(pattern, last)
        assert sample and matches_pattern(sample, pattern)


def test_patterns_that_cannot_be_sampled() -> None:
    assert pattern_sample(r"^(?=.*\d)(?=.*[a-z]).{8,}$") is None  # look-ahead
    assert pattern_sample(r"^a{100000}$") is None
    assert pattern_sample("(") is None and pattern_sample(5) is None


def test_optional_fields_report_what_is_wrong_with_the_value() -> None:
    """FastAPI writes Optional[str] as anyOf string/null. The broken rule must still be named."""
    optional = {"anyOf": [{"type": "string", "maxLength": 3}, {"type": "null"}]}
    assert find_violations(None, optional) == [] and find_violations("abc", optional) == []
    assert [v.keyword for v in find_violations("abcd", optional)] == ["maxLength"]
    assert [v.keyword for v in find_violations(5, optional)] == ["type"]
