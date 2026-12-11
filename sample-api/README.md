# DevPilot AI — Sample Target E-Commerce API

This service acts as the realistic target API for **DevPilot AI** test generation, automated execution, and evaluation. It simulates an Electronic Arts (EA) gaming e-commerce and account backend with realistic endpoints, strict OpenAPI 3.0 schema contracts, and intentionally introduced defect toggles.

## Endpoints

| Method | Path | Summary | Auth Required |
|---|---|---|---|
| `POST` | `/auth/login` | Authenticate with username and password, returns JWT token | No |
| `POST` | `/users` | Register a new user account (admin/auditor roles require an admin token) | No |
| `GET` | `/users/{user_id}` | Fetch user profile by ID (own profile, or any profile for admins) | **Yes (Bearer)** |
| `GET` | `/products` | List products with pagination (`skip`, `limit`) and category filter | No |
| `POST` | `/orders` | Place order for authenticated user with inventory deduction | **Yes (Bearer)** |
| `GET` | `/admin/defects` | Inspect current defect toggle states | **Yes (admin)** |
| `POST` | `/admin/defects/toggle` | Enable/disable a specific defect | **Yes (admin)** |
| `POST` | `/admin/reset` | Restore seed data and reset all defects to False | **Yes (admin)** |

## Defect Injection Hooks (For 5-Way Failure Taxonomy Demonstration)

- `negative_quantity_allowed`: Allows negative item quantity in `/orders`, returning `201 Created` with a negative total balance (demonstrating regression bug detection).
- `unhandled_500_on_user_not_found`: Throws unhandled exception on `GET /users/{id}` for missing users, causing HTTP `500 Internal Server Error` (demonstrating execution error detection).
- `broken_schema_on_products`: Replaces `price` float with a string in `GET /products` (demonstrating contract violation detection).
- `auth_bypass_on_orders`: Bypasses JWT Bearer token check on `POST /orders` (demonstrating security regression detection).

## Security Notes

- Passwords are stored as bcrypt hashes. The seed accounts (`qa_user`, `admin_user`, `inactive_user`) use public demo passwords, so do not expose this API to the internet.
- JWTs are signed with `SAMPLE_API_JWT_SECRET` (a random key is generated per start if unset). Admin access is decided by the role stored on the account, not by token claims.
- To toggle defects, log in as `admin_user` via `POST /auth/login` and send the token as `Authorization: Bearer <token>`.

## Running the API Locally

```bash
# From workspace root:
uvicorn app.main:app --app-dir sample-api --host 127.0.0.1 --port 8001 --reload
```

## Running the Automated Test Suite

```bash
# Run pytest with 97%+ code coverage:
pytest sample-api/tests -v --cov=sample-api/app --cov-report=term-missing

# Run standalone deterministic HTTPX harness:
python sample-api/tests/test_harness_runner.py
```
