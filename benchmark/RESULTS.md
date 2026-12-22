# Benchmark: does the agent find bugs?

The target is a small hotel booking API ([`hotel_api.py`](hotel_api.py)) with a hand-written contract ([`hotel_openapi.yaml`](hotel_openapi.yaml)) and 38 bugs that can be switched on one at a time. It is separate from the demo's sample API. Each bug is switched on alone, and it counts as found when a test fails that passed on the bug-free API.

| Kind of bug | Found |
| --- | --- |
| Accepts invalid input, or refuses valid input | 15 of 15 |
| Server crash | 4 of 4 |
| Missing access control | 4 of 4 |
| Response breaks its schema | 7 of 7 |
| Wrong status code | 2 of 2 |
| Wrong behaviour, valid-looking response | 3 of 6 |
| **All** | **35 of 38** |

On the bug-free API, 0 of 94 tests fail, so there are 0 false alarms. Those tests check 120 of the contract's 120 rules.

## Before and after contract coverage

The API and all 38 bugs were written first and scored against the version of the agent that existed then.

| Version | Bugs found | False alarms | Tests |
| --- | --- | --- | --- |
| Example-based generation only | 11 of 38 | 8 | 30 |
| With contract coverage, real IDs and read-back checks | see above | see above | 94 |

The first version mostly missed limits, formats and allowed values, because it tested a few of each. Its false alarms came from made-up IDs: it asked for a booking that never existed and reported the 422 as a bug.

## What it can't find

The three missed bugs give answers that are wrong but look right: a stay is charged for one night, and two search filters are ignored. Nothing in the contract says how a total is calculated or what a filter should return. Finding those needs a rule written by a person.

## How far to trust this

- One person wrote the API, the bugs and the agent, so this isn't an independent evaluation. The bug list was fixed before the agent was improved and hasn't been changed since.
- The bugs are single and clean. Real ones overlap.
- These scores use the offline generator, so they are repeatable. Tests written by an LLM come on top of the coverage step, not instead of it.

Run it yourself (about 5 seconds):

```bash
python benchmark/run.py
```

CI runs it on every push and fails if fewer than 35 bugs are found or if there is any false alarm.

## Every bug

| Bug | Kind | First test that caught it |
| --- | --- | --- |
| POST /guests accepts a 1-character name | Accepts invalid input | `TC-POS-GUESTS-C07 'name' shorter than 2 characters is rejected` |
| POST /guests accepts a 61-character name | Accepts invalid input | `TC-POS-GUESTS-C08 'name' longer than 60 characters is rejected` |
| POST /guests accepts an invalid email | Accepts invalid input | `TC-POS-GUESTS-C10 'email' that isn't a valid email is rejected` |
| POST /guests accepts a malformed phone number | Accepts invalid input | `TC-POS-GUESTS-C12 'phone' that doesn't match its pattern is rejected` |
| POST /guests accepts a guest without an email | Accepts invalid input | `TC-POS-GUESTS-002 Missing required field 'email' is rejected` |
| POST /guests without a name returns 500 | Server crash | `TC-POS-GUESTS-C05 Missing 'name' is rejected` |
| POST /guests accepts an unknown loyalty tier | Accepts invalid input | `TC-POS-GUESTS-C14 Unlisted value for 'loyalty_tier' is rejected` |
| POST /bookings accepts 0 nights | Accepts invalid input | `TC-POS-BOOKINGS-003 'nights' below allowed range (0) is rejected` |
| POST /bookings accepts 31 nights | Accepts invalid input | `TC-POS-BOOKINGS-C16 'nights' above 30 is rejected` |
| POST /bookings rejects 6 guests, which the contract allows | Accepts invalid input | `TC-POS-BOOKINGS-C02 The largest documented values are accepted` |
| POST /bookings accepts 4 extras | Accepts invalid input | `TC-POS-BOOKINGS-C20 More than 3 items in 'extras' is rejected` |
| POST /bookings accepts duplicate extras | Accepts invalid input | `TC-POS-BOOKINGS-C21 Duplicate items in 'extras' are rejected` |
| POST /bookings accepts 201-character notes | Accepts invalid input | `TC-POS-BOOKINGS-C25 'notes' longer than 200 characters is rejected` |
| GET /rooms accepts limit=51 | Accepts invalid input | `TC-GET-ROOMS-002 Query 'limit' above maximum (50) is rejected` |
| GET /rooms with offset=-1 returns 500 | Server crash | `TC-GET-ROOMS-004 Query 'offset' below minimum (0) is rejected` |
| GET /rooms accepts an unknown room type | Accepts invalid input | `TC-GET-ROOMS-C03 Unlisted value for 'type' is rejected` |
| POST /bookings with a malformed date returns 500 | Server crash | `TC-POS-BOOKINGS-C13 Wrong type for 'check_in' is rejected` |
| PATCH /bookings/{id} accepts 31 nights | Accepts invalid input | `TC-PAT-BOOKINGS-C07 'nights' above 30 is rejected` |
| POST /bookings works without a token | Missing access control | `TC-POS-BOOKINGS-005 POST /bookings without credentials is rejected with 401` |
| GET /guests/{id} works without a token | Missing access control | `TC-GET-GUESTS-002 GET /guests/{guest_id} without credentials is rejected with 401` |
| DELETE /bookings/{id} works without a token | Missing access control | `TC-DEL-BOOKINGS-002 DELETE /bookings/{booking_id} without credentials is rejected with 401` |
| GET /bookings/{id} accepts any token | Missing access control | `TC-GET-BOOKINGS-C02 Invalid credentials are rejected with 401` |
| GET /rooms returns prices as strings | Response breaks its schema | `TC-GET-ROOMS-001 Valid GET /rooms returns 200 with a contract-compliant body` |
| GET /rooms/{id} leaves out capacity | Response breaks its schema | `TC-GET-ROOMS-001 Valid GET /rooms/{room_id} returns 200 with a contract-compliant body` |
| POST /bookings returns an undocumented status value | Response breaks its schema | `TC-POS-BOOKINGS-001 Valid POST /bookings returns 201 with a contract-compliant body` |
| POST /bookings returns a negative total | Response breaks its schema | `TC-POS-BOOKINGS-001 Valid POST /bookings returns 201 with a contract-compliant body` |
| POST /guests returns 200 instead of 201 | Response breaks its schema | `TC-POS-GUESTS-001 Valid POST /guests returns 201 with a contract-compliant body` |
| GET /guests/{id} leaks an internal field | Response breaks its schema | `TC-GET-GUESTS-001 Valid GET /guests/{guest_id} returns 200 with a contract-compliant body` |
| GET /bookings/{id} returns created_at in the wrong format | Response breaks its schema | `TC-GET-BOOKINGS-001 Valid GET /bookings/{booking_id} returns 200 with a contract-compliant body` |
| GET /bookings/{id} returns 200 and null for an unknown ID | Wrong status code | `TC-GET-BOOKINGS-C01 Unknown booking_id returns 404` |
| GET /rooms/{id} returns 500 for an unknown room | Server crash | `TC-GET-ROOMS-C01 Unknown room_id returns 404` |
| DELETE /bookings/{id} returns 204 for an unknown ID | Wrong status code | `TC-DEL-BOOKINGS-C01 Unknown booking_id returns 404` |
| POST /bookings charges one night whatever the stay | Wrong behaviour | **missed** |
| GET /rooms ignores a valid limit | Wrong behaviour | **missed** |
| GET /rooms ignores a valid type filter | Wrong behaviour | **missed** |
| DELETE /bookings/{id} returns 204 but keeps the booking | Wrong behaviour | `TC-DEL-BOOKINGS-001 Valid DELETE /bookings/{booking_id} returns 204 with a contract-compliant body` |
| PATCH /bookings/{id} returns the change but does not save it | Wrong behaviour | `TC-PAT-BOOKINGS-001 Valid PATCH /bookings/{booking_id} returns 200 with a contract-compliant body` |
| GET /guests/{id} returns another guest's data | Wrong behaviour | `TC-POS-GUESTS-001 Valid POST /guests returns 201 with a contract-compliant body` |
