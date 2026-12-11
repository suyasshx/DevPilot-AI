# DevPilot AI: Autonomous API QA Agent

[![CI](https://github.com/suyasshx/DevPilot-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/suyasshx/DevPilot-AI/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-Render-46e3b7?logo=render&logoColor=black)](https://devpilot-ai-omkz.onrender.com)
[![Instant replay](https://img.shields.io/badge/instant%20replay-GitHub%20Pages-222?logo=github)](https://suyasshx.github.io/DevPilot-AI/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-orange.svg)](https://langchain-ai.github.io/langgraph/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-blue.svg)](https://www.typescriptlang.org/)

**DevPilot AI reads an API's OpenAPI contract, generates tests grounded in that contract and in your QA knowledge base, runs them against the live API, and explains every failure.** It separates real API bugs from problems with the tests themselves or with the infrastructure.

### ▶ [Try the live demo](https://devpilot-ai-omkz.onrender.com) · or the [instant replay](https://suyasshx.github.io/DevPilot-AI/): one click, no sign-up

The demo opens a private, temporary workspace with a sample e-commerce API that has **4 planted bugs**. The agent finds all of them:

![DevPilot AI demo: opening the live demo, inspecting a bug the agent caught, and launching the agent](docs/images/demo.gif)

| Planted bug | What the agent reports |
|---|---|
| Unknown user ID crashes the server | `execution_error`: expected 404, got 500 |
| Product price returned as text, not a number | `contract_violation`: response body fails the documented schema at `items[0].price` |
| Negative order quantity accepted | `contract_violation`: boundary test expected 422, got 201 |
| Orders accepted without logging in | `contract_violation`: security test expected 401, got 201 |

With the bugs switched off, the same tests all pass, so the agent doesn't report false alarms.

> **Live demo:** the real agent running on Render's free tier; if it has been idle it can take up to a minute to wake up.
>
> **Instant replay:** loads immediately and never sleeps; it plays back a real recorded session of the same system (rebuilt by CI on every push).

---

## What I built

- **Agentic test pipeline.** A LangGraph state machine: discover the endpoint contract, retrieve relevant QA rules and past bug reports (RAG), generate declarative test cases, validate them against the contract with a self-repair loop, execute them, and classify the results.
- **Contract-grounded test generation.** Tests are derived from the OpenAPI schemas: valid requests from the spec's examples and limits, missing required fields, values just outside documented limits, unknown resource IDs, and missing credentials. Every expected status code comes from the contract. With a Groq API key the generation step uses an LLM (Llama 3.3 70B); without one, a deterministic offline generator is used.
- **5-way failure taxonomy.** Each failure is classified as a contract violation, an execution error (server crash), an invalid test, a generation error, or an infrastructure failure, so real API bugs stand out.
- **Full-stack product.** FastAPI backend, React + TypeScript dashboard, live log streaming (Server-Sent Events), and self-contained HTML reports.
- **Security.** User accounts with bcrypt and JWT, per-user data isolation, email password reset, rate limiting (Redis-backed), security headers and CSP, SSRF protection for test targets, and sanitized logs.
- **Deployment.** The live demo runs as a single Python process on Render's free tier, described in one file (`render.yaml`). A static replay of a real session is rebuilt and published to GitHub Pages by CI on every push. PostgreSQL with Alembic migrations, health checks and structured logs are supported for real use.
- **Tested.** 160+ automated tests (backend and sample API). CI runs them on SQLite and PostgreSQL, checks that every database model change has a migration, and audits dependencies for known vulnerabilities.

| Inspecting a caught bug | Running the agent |
|---|---|
| ![Evidence for a failed test: the request sent, the response received and the failed assertion](docs/images/bug-evidence.png) | ![The QA agent page: endpoint selection, live telemetry log and run result](docs/images/qa-agent.png) |
| **Execution runs and failure taxonomy** | **Shareable HTML report** |
| ![Execution runs with pass rate, latency and 5-way failure taxonomy](docs/images/execution-runs.png) | ![Standalone HTML test report](docs/images/html-report.png) |

---

## Architecture

```
  OpenAPI spec (.json/.yaml)        QA guidelines & bug reports
            │                                   │
            ▼                                   ▼
  ┌──────────────────────┐          ┌──────────────────────────┐
  │ OpenAPI parser       │          │ Chunking + embeddings    │
  │ $ref resolution,     │          │ stored in the database,  │
  │ SHA-256 dedup        │          │ cosine-similarity search │
  └──────────┬───────────┘          └────────────┬─────────────┘
             └────────────────┬──────────────────┘
                              ▼
            ┌──────────────────────────────────┐
            │ LangGraph QA workflow            │
            │ discover → RAG ground → generate │
            │ → validate ⟲ self-repair         │
            │ → execute → classify → persist   │
            └───────┬─────────────────┬────────┘
                    ▼                 ▼
     ┌─────────────────────┐   ┌──────────────────────┐      ┌────────────────┐
     │ Contract validator  │   │ HTTP test executor   │─────▶│ Target API     │
     │ (Pydantic + spec)   │   │ SSRF host allowlist, │      │ (live service) │
     └─────────────────────┘   │ response schema check│      └────────────────┘
                               └──────────┬───────────┘
                                          ▼
                        5-way failure taxonomy → runs, results, logs
                                          ▼
                 React dashboard (live SSE log)  ·  standalone HTML report
```

---

## How it works

### 1. Contracts and knowledge
- **Ingest contracts:** upload an OpenAPI 3.0/3.1 specification (JSON or YAML). The parser resolves `$ref` pointers (including cyclic ones), guards against exponential expansion, and uses SHA-256 checksums to skip duplicate uploads.
- **Add QA knowledge:** upload Markdown QA guidelines and JSON bug reports. They are chunked and embedded (with `sentence-transformers` / all-MiniLM-L6-v2 when installed; otherwise a lightweight deterministic hashing embedder) and retrieved by cosine similarity. On the bundled benchmark the retriever scores **Recall@3 = 100%** and **MRR = 0.80**.

### 2. Multi-step LangGraph workflow
1. **Endpoint discovery:** parameters, request body schema and documented responses.
2. **RAG grounding:** the most relevant QA rules and historical bug reports for this endpoint.
3. **Test synthesis:** declarative test cases across 5 categories (`positive`, `negative`, `boundary`, `security`, `regression`).
4. **Contract validation:** every test is checked against declared status codes, path parameters and body types.
5. **Self-repair:** if validation fails, the errors are fed back to the generator to correct itself (up to N attempts).
6. **Execution:** requests are sent to the target with timeouts, an SSRF host allowlist, and credential headers masked in stored evidence. Responses are checked against the documented response schema.
7. **Classification:** every outcome is classified with the 5-way taxonomy and saved for inspection, reporting and reruns.

### 3. The 5-way failure taxonomy
Grouping every non-2xx response as a "failure" hides what actually went wrong. DevPilot AI classifies each outcome:

| Category | Meaning | Root cause |
|---|---|---|
| **`none`** | All status and schema assertions passed | Working as expected |
| **`contract_violation`** | Status code or response body contradicts the contract | **Real API bug** |
| **`execution_error`** | Target crashed with an unhandled 5xx | **Real API bug** |
| **`invalid_test`** | Test rejected before execution (e.g. impossible status code) | Generator mistake |
| **`generation_error`** | Generator produced malformed JSON or an invalid test schema | Generator / prompt issue |
| **`infrastructure_failure`** | Target unreachable, timed out, or blocked by the SSRF guard | Network / infrastructure |

### 4. Reports and dashboard
- Single-file HTML reports that work offline: KPI cards, taxonomy breakdown, request/response evidence and the full audit log. They open through short-lived, single-report links and are served in a sandbox.
- React + TypeScript dashboard with a project switcher, endpoint explorer, knowledge search, live run log and one-click reruns.

---

## The sample target API

`sample-api/` is an e-commerce API used as the test target. It has 4 bugs that can be switched on or off:

1. **`negative_quantity_allowed`:** accepts negative item quantities at checkout instead of rejecting them with 422.
2. **`unhandled_500_on_user_not_found`:** crashes with a 500 instead of returning 404 for unknown users.
3. **`broken_schema_on_products`:** returns each product's `price` as a string instead of a number, breaking the documented schema.
4. **`auth_bypass_on_orders`:** accepts orders without an authentication token.

The live demo starts with all four switched on (`SAMPLE_API_DEFECTS=all`).

---

## Quick Start Guide

### Prerequisites
- Python 3.11+
- Node.js 22+
- (Optional) Groq API key for LLM test generation. Without one, the deterministic offline contract-based generator is used.

### Option 1: Deploy the live demo on Render (free)

The whole demo runs as **one Python process**: the FastAPI backend also serves the built dashboard and runs the sample target API (with its planted bugs) inside itself at `/sample-api`. Render's free tier runs it straight from this repository; everything is described in [`render.yaml`](render.yaml).

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/suyasshx/DevPilot-AI)

1. Click the button and sign in to Render with GitHub (no credit card needed).
2. Click **Apply**. Render runs the build command (install Python packages, build the dashboard) and then the start command (`uvicorn`).
3. Your demo is live at `https://<service-name>.onrender.com`.

Data is kept in SQLite and resets whenever the service restarts, so every visitor starts clean. Free services sleep after 15 minutes without visitors; the [`keep-demo-awake`](.github/workflows/keep-demo-awake.yml) GitHub Action sends one request to `/healthz` every 12 minutes (set a repository variable `LIVE_DEMO_URL` if your Render URL differs from `https://devpilot-ai-omkz.onrender.com`).

### Option 2: Replay demo on GitHub Pages (free, never sleeps)

On every push, the [`pages`](.github/workflows/pages.yml) workflow starts the real backend in CI, lets the agent test the sample API, records every response with [`scripts/capture_replay.py`](scripts/capture_replay.py), and publishes a static build of the dashboard that plays the recording back. Visitors can browse runs, inspect failures, open reports and "launch" the agent (replaying a real recorded run). Nothing in it is invented.

To enable it: repository **Settings → Pages → Build and deployment → Source: GitHub Actions**. The site is published at `https://<user>.github.io/<repo>/`.

**Monitoring.** `GET /healthz` returns `200` when the API can reach its database and `503` when it can't, which suits uptime monitors. The backend logs one JSON object per line with a `request_id` (also returned as `X-Request-ID`); query strings and tokens are never logged.

**Using it for real (not just the demo).** Set `DEMO_MODE=false`, point `DATABASE_URL` at PostgreSQL, run `cd backend && alembic upgrade head`, set `SECRET_KEY`, the `SMTP_*` settings for password-reset emails, and `ALLOWED_TARGET_HOSTS` for the APIs you want to test. After changing models, generate a migration with `cd backend && alembic revision --autogenerate -m "describe change"`; CI fails if a model change has no migration.

### Option 3: Running Locally

#### 1. Setup Backend & Target API
```bash
# Clone the repository
git clone https://github.com/suyasshx/DevPilot-AI.git
cd DevPilot-AI

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies (the -dev files add the test tooling)
pip install -r backend/requirements-dev.txt
pip install -r sample-api/requirements-dev.txt

# Optional: copy the env template (a temporary SECRET_KEY is generated in development if unset)
cp .env.example .env
```

The backend creates its tables automatically in development (SQLite by default). To use PostgreSQL locally, set `DATABASE_URL=postgresql+asyncpg://...` and run `cd backend && alembic upgrade head`.

#### 2. Run the Test Suites
```bash
# Run all platform unit and integration tests
python scripts/run_tests.py
```

#### 3. Start the Backend Services
```bash
# Terminal 1: DevPilot AI Backend
uvicorn backend.app.main:app --port 8000 --reload

# Terminal 2: Sample Target API (or point to your own app)
uvicorn sample-api.app.main:app --port 8001 --reload
```

#### 4. Start the Web Dashboard
```bash
cd frontend
npm install
npm run dev
```
Navigate to `http://localhost:3000`, create an account, and sign in.

---

## Security

- **Accounts & authentication:** users register and sign in with email + password. Passwords are hashed with bcrypt (per-password salt) and never stored or logged in plain text. Sessions use short-lived signed JWT access tokens (`ACCESS_TOKEN_EXPIRE_MINUTES`, default 60).
- **Account recovery:** "Forgot password" emails a single-use reset link that expires after 30 minutes (only a hash of it is stored). Changing or resetting a password, or "Sign out all devices", immediately revokes every existing session. Optional email verification (`REQUIRE_EMAIL_VERIFICATION=true`).
- **Authorization:** every API route except `/api/v1/auth/*` requires a token. Projects belong to the user who created them; other users get `404`. Accounts flagged `is_admin` in the database can see all projects (there is intentionally no API to grant admin). HTML reports open through 5-minute links scoped to one report and are served in a sandbox.
- **Transport:** HTTPS is provided by the hosting platform (Render, GitHub Pages); responses carry HSTS-friendly security headers.
- **Secrets:** all keys come from environment variables (`.env`, which is git-ignored). In production the app refuses to start without a strong `SECRET_KEY` or with `DEBUG=True`.
- **Rate limiting:** per-IP limits (default 120 requests/min, 10/min for sign-in, sign-up and recovery endpoints); set `REDIS_URL` to share them across several processes or servers.
- **Hardening:** strict CORS allowlist, security headers and CSP, upload size limits, input validation, SSRF allowlist (`ALLOWED_TARGET_HOSTS`) for test targets, generic error messages (details only in server logs), and tokens kept out of logs.
- **Dependency checks:** CI runs `pip-audit` and `npm audit` on every push, and the test suite on both SQLite and PostgreSQL.
- **Sample API:** its four defect toggles are intentional vulnerabilities for demos. Its admin routes require an admin token, and its seed account passwords (in `sample-api/app/database.py`) are public test credentials. In the live demo it runs inside the backend at `/sample-api` and only holds throwaway data.

---

## Project Structure

```
├── backend/
│   ├── app/
│   │   ├── agent/             # LangGraph StateGraph DAG, tools, isolated executor, taxonomy classifier
│   │   ├── api/routes/        # REST endpoints (projects, specs, knowledge, generation, workflow, execution)
│   │   ├── db/                # SQLAlchemy async session & database models
│   │   ├── ingestion/         # OpenAPI recursive parser & SHA256 checksum deduplication
│   │   ├── llm/               # Groq provider, offline contract-based test generator, prompts
│   │   ├── models/            # SQLAlchemy 2.0 ORM models
│   │   ├── rag/               # Embeddings, database-backed vector search & retrieval benchmark
│   │   ├── schemas/           # Pydantic v2 declarative schemas
│   │   ├── services/          # Business logic: workflows, generation, execution, reports, demo mode
│   │   ├── templates/         # Offline standalone HTML report Jinja2 template
│   │   └── validation/        # Deterministic contract validator & signature deduplicator
│   ├── alembic/               # Database migrations
│   └── tests/                 # Unit & integration tests (108 tests)
├── frontend/                  # React 19 + TypeScript + Vite modern dashboard
│   ├── src/
│   │   ├── components/        # Overview, SpecsView, KnowledgeView, WorkflowLaunch, RunsView
│   │   ├── services/          # Typed API client
│   │   └── types/             # TypeScript contract definitions
├── sample-api/                # Target e-commerce API with toggleable defect injection hooks
│   └── tests/                 # Target API tests (44 tests)
├── sample-data/               # Sample OpenAPI specs, QA guidelines, and historical bug reports
├── docs/images/               # README screenshots and demo GIF
├── scripts/
│   ├── run_tests.py           # Unified test runner across backend and target API
│   └── capture_replay.py      # Records a real demo session for the GitHub Pages replay
└── render.yaml                # Live demo on Render (one Python process, no Docker)
```

---

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for more information.
