# DevPilot AI sample target API

This is the API that DevPilot AI tests in its demo. It simulates an EA gaming e-commerce and account backend, with an OpenAPI 3.0 contract and four bugs that can be switched on to show what the agent catches.

## Endpoints

| Method | Path | Summary | Auth required |
|---|---|---|---|
| `POST` | `/auth/login` | Authenticate with username and password, returns a JWT | No |
| `POST` | `/users` | Register a new user account (admin and auditor roles require an admin token) | No |
| `GET` | `/users/{user_id}` | Fetch a user profile by ID (your own, or any profile for admins) | Yes (Bearer) |
| `GET` | `/products` | List products with pagination (`skip`, `limit`) and a category filter | No |
| `POST` | `/orders` | Place an order for the signed-in user and deduct inventory | Yes (Bearer) |
| `GET` | `/admin/defects` | See which defects are switched on | Yes (admin) |
| `POST` | `/admin/defects/toggle` | Switch a defect on or off | Yes (admin) |
| `POST` | `/admin/reset` | Restore the seed data and switch every defect off | Yes (admin) |

## Defect toggles

Each defect maps to a category in DevPilot AI's failure taxonomy:

- `negative_quantity_allowed`: `/orders` accepts a negative item quantity and returns `201 Created` with a negative total. The agent catches it as a regression.
- `unhandled_500_on_user_not_found`: `GET /users/{id}` throws an unhandled exception for missing users and returns `500 Internal Server Error`. The agent reports an execution error.
- `broken_schema_on_products`: `GET /products` returns `price` as a string instead of a float. The agent reports a contract violation.
- `auth_bypass_on_orders`: `POST /orders` skips the JWT Bearer token check. The agent catches it as a security regression.

## Security notes

- Passwords are stored as bcrypt hashes. The seed accounts (`qa_user`, `admin_user`, `inactive_user`) use public demo passwords, so don't expose this API to the internet.
- JWTs are signed with `SAMPLE_API_JWT_SECRET`, or with a random key generated at each start if it is unset. Admin access comes from the role stored on the account, not from token claims.
- To toggle defects, sign in as `admin_user` with `POST /auth/login` and send the token as `Authorization: Bearer <token>`.

## Running the API locally

```bash
# From workspace root:
uvicorn app.main:app --app-dir sample-api --host 127.0.0.1 --port 8001 --reload
```

## Running the tests

```bash
# Run pytest with 97%+ code coverage:
pytest sample-api/tests -v --cov=sample-api/app --cov-report=term-missing

# Run standalone deterministic HTTPX harness:
python sample-api/tests/test_harness_runner.py
```
