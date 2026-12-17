# DevPilot AI: an agent that tests APIs against their contract

[![CI](https://github.com/suyasshx/DevPilot-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/suyasshx/DevPilot-AI/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-Render-46e3b7?logo=render&logoColor=black)](https://devpilot-ai-omkz.onrender.com)
[![Instant replay](https://img.shields.io/badge/instant%20replay-GitHub%20Pages-222?logo=github)](https://suyasshx.github.io/DevPilot-AI/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-orange.svg)](https://langchain-ai.github.io/langgraph/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-blue.svg)](https://www.typescriptlang.org/)

DevPilot AI reads an API's OpenAPI contract, writes tests from that contract and from your QA notes, runs them against the live API, and explains every failure. It tells real API bugs apart from broken tests and network problems.

[Try the live demo](https://devpilot-ai-omkz.onrender.com) or the [instant replay](https://suyasshx.github.io/DevPilot-AI/). Both open with one click and need no sign-up.

The demo opens a private, temporary workspace with a sample e-commerce API that has 4 planted bugs. The agent finds all of them:

![DevPilot AI: opening the demo, jumping to POST /orders with the command palette, running the agent live, and inspecting a caught bug (expected 401, got 201)](docs/images/demo.gif)

[Watch the walkthrough in full quality (MP4)](docs/videos/devpilot-walkthrough.mp4)

| Planted bug | What the agent reports |
|---|---|
| Unknown user ID crashes the server | `execution_error`: expected 404, got 500 |
| Product price returned as text, not a number | `contract_violation`: response body fails the documented schema at `items[0].price` |
| Negative order quantity accepted | `contract_violation`: boundary test expected 422, got 201 |
| Orders accepted without logging in | `contract_violation`: security test expected 401, got 201 |

With the bugs switched off, the same tests all pass, so the agent doesn't raise false alarms.

The live demo is the real agent running on Render's free tier. If nobody has used it for a while it can take up to a minute to wake up. The instant replay loads immediately and never sleeps: it plays back a real recorded session of the same system, and CI rebuilds it on every push.

## What I built

- An agentic test pipeline built as a LangGraph state machine. It reads the endpoint contract, retrieves relevant QA rules and past bug reports (RAG), writes declarative test cases, validates them against the contract with a self-repair loop, runs them and classifies the results.
- Test generation grounded in the OpenAPI schemas: valid requests from the spec's examples and limits, missing required fields, values just outside documented limits, unknown resource IDs and missing credentials. Every expected status code comes from the contract. With a Groq API key the generation step uses an LLM (Llama 3.3 70B); without one, a deterministic offline generator writes the tests.
- A 5-way failure taxonomy. Each failure is a contract violation, an execution error (server crash), an invalid test, a generation error or an infrastructure failure, so real API bugs stand out from the noise.
- A full product around it: FastAPI backend, a React and TypeScript dashboard (see [Frontend](#frontend)), live log streaming over Server-Sent Events, and self-contained HTML reports.
- Security work: user accounts with bcrypt and JWT, per-user data isolation, email password reset, Redis-backed rate limiting, security headers and CSP, SSRF protection for test targets, and sanitized logs.
- Deployment: the live demo runs as one Python process on Render's free tier, described in a single `render.yaml`. CI records a real session and publishes it to GitHub Pages as a static replay on every push. For real use it supports PostgreSQL with Alembic migrations, health checks and structured logs.
- Tests: 207 automated tests: 133 for the backend, 45 for the sample API and 29 for the dashboard. CI runs the backend suite on SQLite and PostgreSQL, fails if a database model change has no migration, lints the frontend, and audits dependencies for known vulnerabilities.

| Landing page | Overview |
|---|---|
| ![Landing page with a recorded run of the agent on POST /orders](docs/images/landing.png) | ![Overview with pass rate by run and recent runs](docs/images/overview.png) |
| Inspecting a caught bug | Running the agent |
| ![Test inspector: expected 422, got 201, with the request sent, the response received and Copy as cURL](docs/images/bug-evidence.png) | ![Run agent page: pipeline steps ticked off, agent log and run result](docs/images/qa-agent.png) |
| Runs and failure types | Command palette |
| ![Runs page: pass rate, one cell per test, failures by type, and expected and actual status codes](docs/images/execution-runs.png) | ![Command palette searching for orders](docs/images/command-palette.png) |
| Light theme | Shareable HTML report |
| ![Overview in the light theme](docs/images/overview-light.png) | ![Standalone HTML test report: pass rate, failures by type, and the three caught bugs with expected and actual status codes](docs/images/html-report.png) |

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

## How it works

### 1. Contracts and knowledge

You upload an OpenAPI 3.0/3.1 specification as JSON or YAML. The parser resolves `$ref` pointers, cyclic ones included, guards against exponential expansion, and skips duplicate uploads by SHA-256 checksum.

QA knowledge comes from Markdown guidelines and JSON bug reports. They are chunked, embedded and retrieved by cosine similarity. Embeddings use `sentence-transformers` (all-MiniLM-L6-v2) when it is installed and a lightweight deterministic hashing embedder otherwise. On the bundled benchmark the retriever scores Recall@3 = 100% and MRR = 0.80.

### 2. The LangGraph workflow

1. Endpoint discovery: parameters, request body schema and documented responses.
2. RAG grounding: the QA rules and past bug reports most relevant to this endpoint.
3. Test synthesis: declarative test cases in 5 categories (`positive`, `negative`, `boundary`, `security`, `regression`).
4. Contract validation: each test is checked against the declared status codes, path parameters and body types.
5. Self-repair: if validation fails, the errors go back to the generator so it can correct itself, up to N attempts.
6. Execution: requests go to the target with timeouts and an SSRF host allowlist, and credential headers are masked in the stored evidence. Responses are checked against the documented response schema.
7. Classification: every outcome gets a category from the 5-way taxonomy and is saved for inspection, reports and reruns.

### 3. The 5-way failure taxonomy

Calling every non-2xx response a "failure" hides what went wrong, so DevPilot AI classifies each outcome:

| Category | Meaning | Root cause |
|---|---|---|
| `none` | All status and schema assertions passed | Working as expected |
| `contract_violation` | Status code or response body contradicts the contract | Real API bug |
| `execution_error` | Target crashed with an unhandled 5xx | Real API bug |
| `invalid_test` | Test rejected before execution (e.g. impossible status code) | Generator mistake |
| `generation_error` | Generator produced malformed JSON or an invalid test schema | Generator / prompt issue |
| `infrastructure_failure` | Target unreachable, timed out, or blocked by the SSRF guard | Network / infrastructure |

### 4. Reports and dashboard

Each run produces a single-file HTML report that works offline, with summary figures, the taxonomy breakdown, request and response evidence, and the full audit log. Reports open through short-lived links scoped to one report and are served in a sandbox.

The React and TypeScript dashboard has a project switcher, an endpoint explorer, knowledge search, a live run log and one-click reruns. Every failed test shows the status code the contract expected next to the one the API returned. The next section covers how it is built.

## Frontend

The dashboard is React 19, TypeScript, React Router and Vite, with no UI kit: the components and the design tokens behind them are written for this app.

- Every screen has a URL. A run is `/p/<project>/runs/<run>`, one test inside it is `/p/<project>/runs/<run>/<test>`, and the active filter and search sit in the query string, so a failing test can be sent as a link. Back and forward work everywhere, and on GitHub Pages a `404.html` fallback keeps deep links working.
- The keyboard reaches everything. <kbd>Ctrl</kbd>/<kbd>⌘</kbd> <kbd>K</kbd> opens a command palette (an ARIA combobox) over pages, endpoints and runs; <kbd>G</kbd> then a letter switches pages; <kbd>J</kbd> and <kbd>K</kbd> step through tests; <kbd>?</kbd> lists every shortcut.
- The test inspector explains a failure in one sentence built from the recorded evidence, shows the request and response as line-numbered JSON with the fields that broke the schema marked, and copies the request as a cURL command.
- Accessibility: axe-core reports no violations on any screen or dialog in either theme. Dialogs trap focus and hand it back when they close (also when a test was opened from a link), there is a skip link, and animations respect reduced-motion settings.
- Light and dark themes follow the system setting and remember a manual choice. The theme is applied before the first paint by a small external script, so the page never flashes and the CSP can keep `script-src 'self'`.
- Performance: the landing page scores 100 for performance, accessibility, best practices and SEO in Lighthouse on both mobile and desktop (measured locally on the production build). Dashboard pages are split into their own chunks, and IBM Plex is bundled with the app instead of loaded from a font CDN.
- Tests: Vitest and Testing Library cover evidence parsing, the cURL builder, keyboard shortcuts, palette search, theming, dialog focus handling, the main components and route guards. ESLint and the tests run in CI.

## The sample target API

`sample-api/` is an e-commerce API used as the test target. It has 4 bugs that can be switched on or off:

1. `negative_quantity_allowed` accepts negative item quantities at checkout instead of rejecting them with 422.
2. `unhandled_500_on_user_not_found` crashes with a 500 instead of returning 404 for unknown users.
3. `broken_schema_on_products` returns each product's `price` as a string instead of a number, which breaks the documented schema.
4. `auth_bypass_on_orders` accepts orders without an authentication token.

The live demo starts with all four switched on (`SAMPLE_API_DEFECTS=all`).

## Getting started

### Prerequisites

- Python 3.11+
- Node.js 22+
- Optionally, a Groq API key for LLM test generation. Without one, the deterministic offline generator writes the tests from the contract.

### Option 1: deploy the live demo on Render (free)

The whole demo runs as one Python process. The FastAPI backend serves the built dashboard and also runs the sample target API, planted bugs and all, inside itself at `/sample-api`. Render's free tier runs it straight from this repository, configured by [`render.yaml`](render.yaml).

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/suyasshx/DevPilot-AI)

1. Click the button and sign in to Render with GitHub. No credit card is needed.
2. Click Apply. Render runs the build command (installs the Python packages and builds the dashboard) and then the start command (`uvicorn`).
3. Your demo is live at `https://<service-name>.onrender.com`.

Data lives in SQLite and resets whenever the service restarts, so every visitor starts clean. Free services sleep after 15 minutes without visitors, so the [`keep-demo-awake`](.github/workflows/keep-demo-awake.yml) GitHub Action sends one request to `/healthz` every 12 minutes. If your Render URL differs from `https://devpilot-ai-omkz.onrender.com`, set a repository variable `LIVE_DEMO_URL`.

### Option 2: replay demo on GitHub Pages (free, never sleeps)

On every push, the [`pages`](.github/workflows/pages.yml) workflow starts the real backend in CI, lets the agent test the sample API, records every response with [`scripts/capture_replay.py`](scripts/capture_replay.py), and publishes a static build of the dashboard that plays the recording back. Visitors can browse runs, inspect failures, open reports and "launch" the agent, which replays a real recorded run. Everything in it came from the real system.

To enable it, go to the repository's Settings → Pages → Build and deployment and set Source to GitHub Actions. The site is published at `https://<user>.github.io/<repo>/`.

### Monitoring

`GET /healthz` returns `200` when the API can reach its database and `503` when it can't, which suits uptime monitors. The backend logs one JSON object per line with a `request_id`, also returned as `X-Request-ID`. Query strings and tokens are never logged.

### Using it for real

Set `DEMO_MODE=false`, point `DATABASE_URL` at PostgreSQL, run `cd backend && alembic upgrade head`, and set `SECRET_KEY`, the `SMTP_*` settings for password-reset emails, and `ALLOWED_TARGET_HOSTS` for the APIs you want to test. After changing models, generate a migration with `cd backend && alembic revision --autogenerate -m "describe change"`. CI fails if a model change has no migration.

### Option 3: run it locally

#### 1. Set up the backend and the target API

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

In development the backend creates its tables automatically, in SQLite by default. To use PostgreSQL locally, set `DATABASE_URL=postgresql+asyncpg://...` and run `cd backend && alembic upgrade head`.

#### 2. Run the tests

```bash
# Run all platform unit and integration tests
python scripts/run_tests.py
```

#### 3. Start the backend services

```bash
# Terminal 1: DevPilot AI Backend
uvicorn backend.app.main:app --port 8000 --reload

# Terminal 2: Sample Target API (or point to your own app)
uvicorn sample-api.app.main:app --port 8001 --reload
```

#### 4. Start the dashboard

```bash
cd frontend
npm install
npm run dev
```

To check the frontend the way CI does:

```bash
cd frontend
npm run lint && npm test && npm run build
```

Open `http://localhost:3000`, create an account and sign in.

## Security

- Accounts: users register and sign in with email and password. Passwords are hashed with bcrypt, with a salt per password, and are never stored or logged in plain text. Sessions use short-lived signed JWT access tokens (`ACCESS_TOKEN_EXPIRE_MINUTES`, default 60).
- Account recovery: "Forgot password" emails a single-use reset link that expires after 30 minutes, and only a hash of it is stored. Changing or resetting a password, or choosing "Sign out all devices", revokes every existing session at once. Email verification is optional (`REQUIRE_EMAIL_VERIFICATION=true`).
- Authorization: every API route except `/api/v1/auth/*` requires a token. Projects belong to the user who created them, and other users get `404`. Accounts flagged `is_admin` in the database can see all projects; there is deliberately no API to grant admin. HTML reports open through 5-minute links scoped to one report and are served in a sandbox.
- Transport: the hosting platform (Render, GitHub Pages) provides HTTPS, and responses carry HSTS-friendly security headers.
- Secrets: all keys come from environment variables (`.env`, which git ignores). In production the app refuses to start without a strong `SECRET_KEY` or with `DEBUG=True`.
- Rate limiting: per-IP limits of 120 requests a minute by default and 10 a minute for sign-in, sign-up and recovery. Set `REDIS_URL` to share the limits across several processes or servers.
- Hardening: a strict CORS allowlist, security headers and CSP, upload size limits, input validation, an SSRF allowlist (`ALLOWED_TARGET_HOSTS`) for test targets, generic error messages with details only in server logs, and tokens kept out of logs.
- Dependency checks: CI runs `pip-audit` and `npm audit` on every push, and runs the test suite on both SQLite and PostgreSQL.
- Sample API: its four defect toggles are intentional vulnerabilities for demos. Its admin routes require an admin token, and its seed account passwords (in `sample-api/app/database.py`) are public test credentials. In the live demo it runs inside the backend at `/sample-api` and only holds throwaway data.

## Project structure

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
│   └── tests/                 # Unit & integration tests (133 tests)
├── frontend/                  # React 19 + TypeScript + React Router + Vite dashboard
│   ├── src/
│   │   ├── pages/             # Landing, Overview, Endpoints, Knowledge, Run agent, Runs
│   │   ├── components/        # Command palette, test inspector, JSON viewer, chart, dialogs
│   │   ├── lib/               # Routes, keyboard shortcuts, theming, toasts, cURL and evidence parsing
│   │   ├── state/             # Session and workspace data
│   │   ├── services/          # Typed API client and the replay data source
│   │   └── types/             # TypeScript contract definitions
├── sample-api/                # Target e-commerce API with toggleable defect injection hooks
│   └── tests/                 # Target API tests (45 tests)
├── sample-data/               # Sample OpenAPI specs, QA guidelines, and historical bug reports
├── docs/                      # README screenshots, demo GIF and walkthrough video
├── scripts/
│   ├── run_tests.py           # Unified test runner across backend and target API
│   └── capture_replay.py      # Records a real demo session for the GitHub Pages replay
└── render.yaml                # Live demo on Render (one Python process, no Docker)
```

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE).
