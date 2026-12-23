"""
DevPilot AI - Error answers, documented in the OpenAPI contract.
"""

from typing import Any, Dict

from pydantic import BaseModel

_MEANING = {
    400: "The request can't be carried out",
    401: "Missing, wrong or expired credentials",
    403: "Not allowed",
    404: "Not found, or not yours",
    409: "Conflicts with the current state",
    413: "The file is too large",
    429: "Too many requests or runs",
}


class ErrorResponse(BaseModel):
    detail: str


def errors(*codes: int) -> Dict[int | str, Dict[str, Any]]:
    """`responses=` entries for the error codes a route can return."""
    return {code: {"model": ErrorResponse, "description": _MEANING[code]} for code in codes}
