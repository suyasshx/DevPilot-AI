"""
Benchmark target: a small hotel booking API with 38 bugs that can be switched on one at a time.

With no bug active it follows hotel_openapi.yaml exactly. Validation is written by hand (no
Pydantic models) so that each rule can be broken on its own. The benchmark runner sets
`active_bug`, resets the data, and checks whether the agent notices.
"""

import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

TOKEN = "benchmark-token"
GUEST_ID = "7d8f2c1e-4b7a-4c55-9f0e-2a6d1b3c4e5f"

# id -> (kind, what is broken). "logic" bugs return responses that still satisfy the contract,
# so a contract-based tester is not expected to see them. They are listed to keep the score honest.
BUGS: Dict[str, tuple] = {
    "name_min_length_ignored": ("input", "POST /guests accepts a 1-character name"),
    "name_max_length_ignored": ("input", "POST /guests accepts a 61-character name"),
    "email_format_ignored": ("input", "POST /guests accepts an invalid email"),
    "phone_pattern_ignored": ("input", "POST /guests accepts a malformed phone number"),
    "email_not_required": ("input", "POST /guests accepts a guest without an email"),
    "missing_name_crashes": ("crash", "POST /guests without a name returns 500"),
    "tier_enum_ignored": ("input", "POST /guests accepts an unknown loyalty tier"),
    "nights_min_off_by_one": ("input", "POST /bookings accepts 0 nights"),
    "nights_max_ignored": ("input", "POST /bookings accepts 31 nights"),
    "guests_max_off_by_one": ("input", "POST /bookings rejects 6 guests, which the contract allows"),
    "extras_max_items_ignored": ("input", "POST /bookings accepts 4 extras"),
    "extras_duplicates_accepted": ("input", "POST /bookings accepts duplicate extras"),
    "notes_max_length_ignored": ("input", "POST /bookings accepts 201-character notes"),
    "limit_max_ignored": ("input", "GET /rooms accepts limit=51"),
    "negative_offset_crashes": ("crash", "GET /rooms with offset=-1 returns 500"),
    "room_type_enum_ignored": ("input", "GET /rooms accepts an unknown room type"),
    "bad_date_crashes": ("crash", "POST /bookings with a malformed date returns 500"),
    "patch_nights_max_ignored": ("input", "PATCH /bookings/{id} accepts 31 nights"),
    "booking_without_auth": ("auth", "POST /bookings works without a token"),
    "guest_read_without_auth": ("auth", "GET /guests/{id} works without a token"),
    "delete_without_auth": ("auth", "DELETE /bookings/{id} works without a token"),
    "any_token_accepted": ("auth", "GET /bookings/{id} accepts any token"),
    "price_as_string": ("response", "GET /rooms returns prices as strings"),
    "capacity_missing": ("response", "GET /rooms/{id} leaves out capacity"),
    "status_outside_enum": ("response", "POST /bookings returns an undocumented status value"),
    "negative_total": ("response", "POST /bookings returns a negative total"),
    "created_returns_200": ("response", "POST /guests returns 200 instead of 201"),
    "internal_field_leaked": ("response", "GET /guests/{id} leaks an internal field"),
    "bad_timestamp_format": ("response", "GET /bookings/{id} returns created_at in the wrong format"),
    "unknown_booking_returns_200": ("status", "GET /bookings/{id} returns 200 and null for an unknown ID"),
    "unknown_room_crashes": ("crash", "GET /rooms/{id} returns 500 for an unknown room"),
    "delete_unknown_returns_204": ("status", "DELETE /bookings/{id} returns 204 for an unknown ID"),
    "total_ignores_nights": ("logic", "POST /bookings charges one night whatever the stay"),
    "limit_not_applied": ("logic", "GET /rooms ignores a valid limit"),
    "type_filter_not_applied": ("logic", "GET /rooms ignores a valid type filter"),
    "delete_does_nothing": ("logic", "DELETE /bookings/{id} returns 204 but keeps the booking"),
    "patch_not_saved": ("logic", "PATCH /bookings/{id} returns the change but does not save it"),
    "wrong_guest_returned": ("logic", "GET /guests/{id} returns another guest's data"),
}

active_bug: Optional[str] = None
rooms: Dict[str, dict] = {}
guests: Dict[str, dict] = {}
bookings: Dict[str, dict] = {}

ROOM_TYPES = ("single", "double", "suite")
TIERS = ("none", "silver", "gold")
EXTRAS = ("breakfast", "parking", "spa", "late_checkout")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_PHONE = re.compile(r"\+[1-9][0-9]{7,14}")
_ROOM = re.compile(r"R[0-9]{3}")


def reset(bug: Optional[str] = None) -> None:
    """Start from clean data with at most one bug active."""
    global active_bug
    if bug is not None and bug not in BUGS:
        raise ValueError(f"Unknown bug: {bug}")
    active_bug = bug
    rooms.clear(), guests.clear(), bookings.clear()
    for i in range(1, 13):
        kind = ROOM_TYPES[i % 3]
        rooms[f"R{100 + i}"] = {"id": f"R{100 + i}", "type": kind, "price_per_night": 80.0 + 15 * i, "capacity": 1 + i % 6}
    now = _now()
    guests["00000000-0000-4000-8000-000000000001"] = {
        "id": "00000000-0000-4000-8000-000000000001", "name": "Other Guest", "email": "other@example.com",
        "phone": None, "loyalty_tier": "gold", "created_at": now}
    guests[GUEST_ID] = {"id": GUEST_ID, "name": "Asha Rao", "email": "asha@example.com", "phone": None,
                        "loyalty_tier": "none", "created_at": now}


def bug(name: str) -> bool:
    return active_bug == name


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ApiError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        self.status, self.detail = status, detail


def invalid(detail: str) -> ApiError:
    return ApiError(422, detail)


app = FastAPI(title="Hotel Booking API", openapi_url=None, docs_url=None, redoc_url=None)


@app.exception_handler(ApiError)
async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status)


@app.exception_handler(Exception)
async def _crash(_: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


def require_auth(request: Request, skip: bool = False, any_token: bool = False) -> None:
    if skip:
        return
    header = request.headers.get("authorization", "")
    if any_token and header.startswith("Bearer ") and len(header) > 7:
        return
    if header != f"Bearer {TOKEN}":
        raise ApiError(401, "Missing or invalid token")


async def body_of(request: Request) -> Dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        raise invalid("Body must be JSON")
    if not isinstance(data, dict):
        raise invalid("Body must be an object")
    return data


def _uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise invalid("Malformed ID")


def _int(value: Any, field: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise invalid(f"{field} must be an integer")
    if not low <= value <= high:
        raise invalid(f"{field} must be between {low} and {high}")
    return value


def _notes(data: Dict[str, Any]) -> Optional[str]:
    notes = data.get("notes")
    if "notes" in data and not isinstance(notes, str):
        raise invalid("notes must be a string")
    if notes and len(notes) > 200 and not bug("notes_max_length_ignored"):
        raise invalid("notes is too long")
    return notes


# --- Rooms ----------------------------------------------------------------------------------

@app.get("/rooms")
def list_rooms(request: Request) -> Any:
    q = request.query_params
    try:
        limit, offset = int(q.get("limit", 10)), int(q.get("offset", 0))
    except ValueError:
        raise invalid("limit and offset must be integers")
    if limit < 1 or (limit > 50 and not bug("limit_max_ignored")):
        raise invalid("limit must be between 1 and 50")
    if offset < 0:
        if bug("negative_offset_crashes"):
            raise RuntimeError("negative slice")
        raise invalid("offset must not be negative")
    kind = q.get("type")
    if kind is not None and kind not in ROOM_TYPES and not bug("room_type_enum_ignored"):
        raise invalid("unknown room type")
    found = [r for r in rooms.values() if kind is None or r["type"] == kind or bug("type_filter_not_applied")]
    page = found[offset:] if bug("limit_not_applied") else found[offset : offset + limit]
    if bug("price_as_string"):
        page = [{**r, "price_per_night": str(r["price_per_night"])} for r in page]
    return {"items": page, "total": len(found)}


@app.get("/rooms/{room_id}")
def get_room(room_id: str) -> Any:
    if not _ROOM.fullmatch(room_id):
        raise invalid("Malformed room ID")
    room = rooms.get(room_id)
    if room is None:
        if bug("unknown_room_crashes"):
            raise KeyError(room_id)
        raise ApiError(404, "Room not found")
    if bug("capacity_missing"):
        return {k: v for k, v in room.items() if k != "capacity"}
    return room


# --- Guests ---------------------------------------------------------------------------------

@app.post("/guests")
async def create_guest(request: Request) -> Any:
    require_auth(request)
    data = await body_of(request)
    if "name" not in data and bug("missing_name_crashes"):
        raise KeyError("name")
    name, email = data.get("name"), data.get("email")
    if not isinstance(name, str):
        raise invalid("name is required")
    if len(name) < 2 and not bug("name_min_length_ignored"):
        raise invalid("name is too short")
    if len(name) > 60 and not bug("name_max_length_ignored"):
        raise invalid("name is too long")
    if email is None and bug("email_not_required"):
        email = f"{uuid.uuid4().hex}@example.com"
    if not isinstance(email, str) or (not _EMAIL.fullmatch(email) and not bug("email_format_ignored")):
        raise invalid("email is required and must be valid")
    phone = data.get("phone")
    if "phone" in data and (not isinstance(phone, str) or (not _PHONE.fullmatch(phone) and not bug("phone_pattern_ignored"))):
        raise invalid("phone must be in international format")
    tier = data.get("loyalty_tier", "none")
    if not isinstance(tier, str) or (tier not in TIERS and not bug("tier_enum_ignored")):
        raise invalid("unknown loyalty tier")
    if any(g["email"].lower() == email.lower() for g in guests.values()):
        raise ApiError(409, "Email already registered")
    guest = {"id": str(uuid.uuid4()), "name": name, "email": email, "phone": phone,
             "loyalty_tier": tier if tier in TIERS else "none", "created_at": _now()}
    guests[guest["id"]] = guest
    return JSONResponse(guest, status_code=200 if bug("created_returns_200") else 201)


@app.get("/guests/{guest_id}")
def get_guest(guest_id: str, request: Request) -> Any:
    require_auth(request, skip=bug("guest_read_without_auth"))
    guest = guests.get(_uuid(guest_id))
    if guest is None:
        raise ApiError(404, "Guest not found")
    if bug("wrong_guest_returned"):
        return next(iter(guests.values()))
    if bug("internal_field_leaked"):
        return {**guest, "password_hash": "$2b$12$leaked"}
    return guest


# --- Bookings -------------------------------------------------------------------------------

@app.post("/bookings")
async def create_booking(request: Request) -> Any:
    require_auth(request, skip=bug("booking_without_auth"))
    data = await body_of(request)
    for field in ("guest_id", "room_id", "check_in", "nights", "guests"):
        if field not in data:
            raise invalid(f"{field} is required")
    guest_id = _uuid(data["guest_id"])
    room_id = data["room_id"]
    if not isinstance(room_id, str) or not _ROOM.fullmatch(room_id):
        raise invalid("Malformed room ID")
    try:
        if not isinstance(data["check_in"], str):
            raise ValueError
        check_in = date.fromisoformat(data["check_in"]).isoformat()
    except ValueError:
        if bug("bad_date_crashes"):
            raise RuntimeError("unparseable date")
        raise invalid("check_in must be a date")
    nights = _int(data["nights"], "nights", 0 if bug("nights_min_off_by_one") else 1,
                  10_000 if bug("nights_max_ignored") else 30)
    people = _int(data["guests"], "guests", 1, 5 if bug("guests_max_off_by_one") else 6)
    extras = data.get("extras", [])
    if not isinstance(extras, list) or any(e not in EXTRAS for e in extras):
        raise invalid("unknown extra")
    if len(extras) > 3 and not bug("extras_max_items_ignored"):
        raise invalid("too many extras")
    if len(set(extras)) != len(extras) and not bug("extras_duplicates_accepted"):
        raise invalid("extras must be unique")
    notes = _notes(data)
    if guest_id not in guests:
        raise ApiError(404, "Guest not found")
    if room_id not in rooms:
        raise ApiError(404, "Room not found")
    total = rooms[room_id]["price_per_night"] * (1 if bug("total_ignores_nights") else max(nights, 1))
    booking = {"id": str(uuid.uuid4()), "guest_id": guest_id, "room_id": room_id, "check_in": check_in,
               "nights": min(max(nights, 1), 30), "guests": people, "extras": extras, "notes": notes,
               "status": "confirmed", "total_price": total, "created_at": _now()}
    bookings[booking["id"]] = booking
    out = dict(booking)
    if bug("status_outside_enum"):
        out["status"] = "PENDING_REVIEW"
    if bug("negative_total"):
        out["total_price"] = -total
    return JSONResponse(out, status_code=201)


@app.get("/bookings/{booking_id}")
def get_booking(booking_id: str, request: Request) -> Any:
    require_auth(request, any_token=bug("any_token_accepted"))
    booking = bookings.get(_uuid(booking_id))
    if booking is None:
        if bug("unknown_booking_returns_200"):
            return JSONResponse(None)
        raise ApiError(404, "Booking not found")
    if bug("bad_timestamp_format"):
        return {**booking, "created_at": "01/05/2030 10:00"}
    return booking


@app.patch("/bookings/{booking_id}")
async def update_booking(booking_id: str, request: Request) -> Any:
    require_auth(request)
    key = _uuid(booking_id)
    data = await body_of(request)
    changes: Dict[str, Any] = {}
    if "nights" in data:
        nights = _int(data["nights"], "nights", 1, 10_000 if bug("patch_nights_max_ignored") else 30)
        changes["nights"] = min(nights, 30)
    if "notes" in data:
        changes["notes"] = _notes(data)
    if key not in bookings:
        raise ApiError(404, "Booking not found")
    updated = {**bookings[key], **changes}
    if not bug("patch_not_saved"):
        bookings[key] = updated
    return updated


@app.delete("/bookings/{booking_id}")
def cancel_booking(booking_id: str, request: Request) -> Any:
    require_auth(request, skip=bug("delete_without_auth"))
    key = _uuid(booking_id)
    if key not in bookings and not bug("delete_unknown_returns_204"):
        raise ApiError(404, "Booking not found")
    if not bug("delete_does_nothing"):
        bookings.pop(key, None)
    return Response(status_code=204)


reset()
