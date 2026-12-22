"""
DevPilot AI - Read test cases out of a model's reply.
"""

import json
from typing import Any, Dict, List


class UnusableReply(ValueError):
    """The reply isn't a JSON object with a non-empty "test_cases" list."""


def parse_test_cases(raw_text: str) -> List[Dict[str, Any]]:
    """The raw test cases in a model reply, tolerating Markdown fences around the JSON."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text.removesuffix("```").strip()
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise UnusableReply(f"The reply is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or "test_cases" not in data:
        raise UnusableReply("The reply must be a JSON object containing a 'test_cases' list.")
    cases = data["test_cases"]
    if not isinstance(cases, list):
        raise UnusableReply("'test_cases' is not a list.")
    return cases
