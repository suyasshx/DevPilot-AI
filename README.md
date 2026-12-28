# DevPilot AI: an agent that tests APIs against their contract

[![CI](https://github.com/suyasshx/DevPilot-AI/actions/workflows/ci.yml/badge.svg)](https://github.com/suyasshx/DevPilot-AI/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-Render-46e3b7?logo=render&logoColor=black)](https://devpilot-ai-omkz.onrender.com)
[![Instant replay](https://img.shields.io/badge/instant%20replay-GitHub%20Pages-222?logo=github)](https://suyasshx.github.io/DevPilot-AI/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-StateGraph-orange.svg)](https://langchain-ai.github.io/langgraph/)
[![React 19](https://img.shields.io/badge/React-19-61DAFB.svg)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-6.0-blue.svg)](https://www.typescriptlang.org/)

DevPilot AI reads an API's OpenAPI contract, writes a test for every rule in it, runs them against the live API, and explains every failure. It works as a web dashboard, a command and a GitHub Action.

**In a [benchmark](benchmark/RESULTS.md) of 38 injected bugs it finds 35, with no false alarms.** The three it misses return wrong answers that look right, and nothing in the contract contradicts them.

[Try the live demo](https://devpilot-ai-omkz.onrender.com) or the [instant replay](https://suyasshx.github.io/DevPilot-AI/). Both open with one click and need no sign-up.

The demo opens a private, temporary workspace with a sample e-commerce API that has 4 planted bugs. The agent finds all of them:

![DevPilot AI: opening the demo, testing the whole API live, seeing which contract rules were checked, and inspecting a caught bug](docs/images/demo.gif)

[Watch the walkthrough in full quality (MP4)](docs/videos/devpilot-walkthrough.mp4)

| Planted bug | What the agent reports |
|---|---|
| Unknown user ID crashes the server | `execution_error`: expected 404, got 500 |
| Product price returned as text, not a number | `contract_violation`: response body fails the documented schema at `items[0].price` |
| Negative order quantity accepted | `contract_violation`: boundary test expected 422, got 201 |
| Orders accepted without logging in | `contract_violation`: security test expected 401, got 201 |

With the bugs switched off, the same tests all pass.

The live demo is the real agent running on Render's free tier. If nobody has used it for a while it can take up to a minute to wake up. The instant replay loads immediately and never sleeps: it plays back a real recorded session of the same system, and CI rebuilds it on every push.

## What I built

- An agent built as a LangGraph state machine. It reads an endpoint's contract, retrieves related QA rules and past bug reports (RAG), writes tests, checks them against the contract, fills the gaps, runs them and classifies every failure. With a Groq API key an LLM (Llama 3.3 70B) writes the tests; without one, a deterministic generator does.
- Self-repair. A generated test that contradicts the contract goes back to the model with the exact errors. If the model keeps failing, returns junk or can't be reached, the run carries on from the contract alone.
- Contract coverage. It lists every rule a contract states (status codes, required fields, types, limits, formats, allowed values, authentication), measures which ones the tests really check, and writes a test for each one that is left. So the result doesn't depend on what the model happened to think of.
- Tests against real data. `GET /bookings/{id}` needs a booking that exists, so the agent creates one through the API first. It never deletes anything it didn't create.
- Read-back checks for responses that look right but aren't true: an update that isn't saved, a delete that does nothing, someone else's record.
- A benchmark that measures all of this, run by CI on every push.
- A command and a GitHub Action that fail a pull request when the API stops matching its contract. This repository uses it on its own API.
- A dashboard in React and TypeScript that streams each run as it happens (see [Frontend](#frontend)), and self-contained HTML reports.
- Security work: accounts with bcrypt and JWT, per-user data isolation, rate limiting, CSP, SSRF protection for test targets, and limits on what an uploaded spec can make the server do.
- 319 automated tests: 233 for the backend, 45 for the sample API and 41 for the dashboard. CI runs the backend suite on SQLite and PostgreSQL, fails if a model change has no migration, and audits dependencies.

| Landing page | Overview |
|---|---|
| ![Landing page with a recorded run of the agent on POST /orders](docs/images/landing.png) | ![Overview with pass rate by run and recent runs](docs/images/overview.png) |
| Inspecting a caught bug | Running the agent |
| ![Test inspector: expected 422, got 201, with the request sent, the response received and Copy as cURL](docs/images/bug-evidence.png) | ![Run agent page during a whole-API run: pipeline steps, results appearing one by one, and the live log](docs/images/qa-agent.png) |
| Contract coverage | Runs and failure types |
| ![Contract coverage: every rule of GET /products, one of them broken, and the other endpoints below](docs/images/contract-coverage.png) | ![Runs page: pass rate, contract coverage, one cell per test and failures by type](docs/images/execution-runs.png) |
| Light theme | Shareable HTML report |
| ![Overview in the light theme](docs/images/overview-light.png) | ![Standalone HTML test report: pass rate, contract coverage, failures by type and every test](docs/images/html-report.png) |

## Use it on your own API

From a checkout of this repository, with Python 3.11+:

```bash
pip install -r backend/requirements.txt
```

```bash
python scripts/devpilot.py --spec openapi.yaml --url http://localhost:8000 --token "$API_TOKEN"
```

```
  POST /orders                                  20 tests  3 failed
  ...
  Breaks the contract: POST /orders
    POST /orders without credentials is rejected with 401
    Expected status 401, received 201

56 of 65 tests passed. 76 of 85 contract rules tested (89.4%).
```

It exits with 1 when the API breaks its contract and 2 when the API couldn't be tested. `--html`, `--junit` and `--json` write reports, `--knowledge` adds your QA rules, and `--read-only` sends nothing that can change data. `--help` lists the rest.

In GitHub Actions, once your API is running in the job:

```yaml
- uses: suyasshx/DevPilot-AI@recovery/devpilot-ai-initial-upload
  with:
    spec: openapi.yaml
    url: http://localhost:8000
    token: ${{ secrets.API_TOKEN }}
```

The job summary lists each problem. [`ci.yml`](.github/workflows/ci.yml) has a complete example: it tests the sample API with its bugs off (must pass) and on (must fail), then DevPilot AI's own API. The first time I ran it on my own API it found a real bug, a 500 where a 400 belonged, and several answers missing from the contract.

It reads OpenAPI 3.0 and 3.1 and Swagger 2, including specs as large as GitHub's (1,307 operations) and Stripe's. It sends bearer tokens, API keys and basic auth wherever the contract says they go. It doesn't send form or file bodies yet; those tests are listed as untested.

## Benchmark

| Kind of bug | Found |
|---|---|
| Accepts invalid input, or refuses valid input | 15 of 15 |
| Server crash | 4 of 4 |
| Missing access control | 4 of 4 |
| Response breaks its schema | 7 of 7 |
| Wrong status code | 2 of 2 |
| Wrong behaviour, valid-looking response | 3 of 6 |

The target is a second API, separate from the demo, with 38 bugs switched on one at a time. I wrote it before improving the agent and scored the old version first: it found 11 bugs and raised 8 false alarms on a correct API. That result is where contract coverage, real IDs and read-back checks came from.

I wrote the API, the bugs and the agent, so this isn't an independent evaluation. [The results page](benchmark/RESULTS.md) lists every bug, the test that caught it, and what the benchmark can't tell you. `python benchmark/run.py` repeats it in about 5 seconds.

## Architecture

```
  OpenAPI spec (.json/.yaml)        QA guidelines & bug reports
            │                                   │
            ▼                                   ▼
  ┌──────────────────────┐          ┌──────────────────────────┐
  │ OpenAPI parser       │          │ Chunking + embeddings    │
  │ $ref resolution with │          │ stored in the database,  │
  │ size limits          │          │ cosine-similarity search │
  └──────────┬───────────┘          └────────────┬─────────────┘
             └────────────────┬──────────────────┘
                              ▼
          ┌──────────────────────────────────────┐
          │ LangGraph workflow, per endpoint     │
          │ discover → retrieve → generate       │
          │ → validate ⟲ repair → cover gaps     │
          │ → execute → classify                 │
          └───────┬──────────────────────┬───────┘
                  ▼                      ▼
   ┌─────────────────────────┐  ┌─────────────────────────┐      ┌────────────────┐
   │ Contract rules          │  │ HTTP executor           │─────▶│ Target API     │
   │ list, measure, fill gaps│  │ real IDs, credentials,  │      │ (live service) │
   │ schema checks           │  │ SSRF allowlist          │◀─────│                │
   └─────────────────────────┘  └───────────┬─────────────┘      └────────────────┘
                                            ▼
                  failure types + contract coverage → database, live event stream
                                            ▼
          React dashboard  ·  HTML report  ·  command line  ·  GitHub Action
```

## How it works

### 1. Contracts and knowledge

You upload an OpenAPI or Swagger file as JSON or YAML. The parser resolves `$ref` pointers, cyclic ones included. Where a schema refers to so much that it would grow without limit, it keeps the upper levels and leaves the rest unchecked. Duplicate uploads are skipped by checksum.

QA knowledge comes from Markdown guidelines and JSON bug reports. They are chunked, embedded and retrieved by cosine similarity. Embeddings use `sentence-transformers` (all-MiniLM-L6-v2) when it is installed and a lightweight deterministic hashing embedder otherwise. On the bundled benchmark the retriever scores Recall@3 = 100% and MRR = 0.80.

### 2. The workflow

1. Discover: parameters, request body, documented responses and authentication of the endpoint.
2. Retrieve: the QA rules and past bug reports most relevant to it.
3. Generate: test cases in 5 categories (`positive`, `negative`, `boundary`, `security`, `regression`).
4. Validate: a test that expects success must send a request the contract allows, and every expected status must be documented or flagged for review.
5. Repair: tests that fail validation go back to the model with the errors, up to 2 times. Good tests are kept. Whatever is still wrong is dropped and counted, never sent.
6. Cover: find the contract rules no test checks and add a test for each. A request counts for a rule only if that rule is the one thing wrong with it, because otherwise a 422 doesn't say which rule was enforced.
7. Execute: fill in real IDs and credentials, send the tests, check the status and body, and read the resource back where that proves something. Credentials are masked in the stored evidence.
8. Classify: label every failure and record which rules held, broke or weren't tested, and why.

A refusal the contract documents, such as a wrong password or an item out of stock, is recorded as inconclusive. The generated data was at fault, not the API.

Whole-API runs repeat this for each endpoint, reads and creates first, deletes last. Runs continue in the background, so closing the page doesn't stop them.

### 3. The 5-way failure taxonomy

Calling every non-2xx response a "failure" hides what went wrong, so DevPilot AI classifies each outcome. Tests rejected during validation never run; a run counts them separately, so `invalid_test` and `generation_error` are rare.

| Category | Meaning | Root cause |
|---|---|---|
| `none` | All status and schema assertions passed | Working as expected |
| `contract_violation` | Status code or response body contradicts the contract | Real API bug |
| `execution_error` | Target crashed with an unhandled 5xx | Real API bug |
| `invalid_test` | Test definition makes no sense (e.g. an impossible status code) | Generator mistake |
| `generation_error` | The test itself could not be read | Generator / prompt issue |
| `infrastructure_failure` | Target unreachable, timed out, or blocked by the SSRF guard | Network / infrastructure |

### 4. Reports and dashboard

Each run produces a single-file HTML report that works offline, with summary figures, contract coverage, the taxonomy breakdown, request and response evidence, and the full audit log. Reports open through short-lived links scoped to one report and are served in a sandbox.

The React and TypeScript dashboard has a project switcher, an endpoint explorer, knowledge search, live runs you can stop, a coverage view and one-click reruns. Credentials are never stored, so a rerun that needs one asks for it. Every failed test shows the status code the contract expected next to the one the API returned. The next section covers how it is built.

## Frontend

The dashboard is React 19, TypeScript, React Router and Vite, with no UI kit: the components and the design tokens behind them are written for this app.

- Every screen has a URL. A run is `/p/<project>/runs/<run>`, one test inside it is `/p/<project>/runs/<run>/<test>`, and the active filter and search sit in the query string, so a failing test can be sent as a link. Back and forward work everywhere, and on GitHub Pages a `404.html` fallback keeps deep links working.
- Runs stream over Server-Sent Events, read with `fetch` because `EventSource` can't send an `Authorization` header. If the stream drops, the page falls back to polling. A run started in another tab, or before a reload, is picked up where it is.
- The keyboard reaches everything. <kbd>Ctrl</kbd>/<kbd>⌘</kbd> <kbd>K</kbd> opens a command palette (an ARIA combobox) over pages, endpoints and runs; <kbd>G</kbd> then a letter switches pages; <kbd>J</kbd> and <kbd>K</kbd> step through tests; <kbd>?</kbd> lists every shortcut.
- The test inspector explains a failure in one sentence built from the recorded evidence, shows the request and response as line-numbered JSON with the fields that broke the schema marked, and copies the request as a cURL command.
- Accessibility: axe-core reports no violations on any screen or dialog in either theme. Dialogs trap focus and hand it back when they close (also when a test was opened from a link), there is a skip link, and animations respect reduced-motion settings.
- Light and dark themes follow the system setting and remember a manual choice. The theme is applied before the first paint by a small external script, so the page never flashes and the CSP can keep `script-src 'self'`.
- Performance: the landing page scores 100 for performance, accessibility, best practices and SEO in Lighthouse on both mobile and desktop (measured locally on the production build). Dashboard pages are split into their own chunks, and IBM Plex is bundled with the app instead of loaded from a font CDN.
- Tests: Vitest and Testing Library cover the event stream, live runs, the coverage view, evidence parsing, the cURL builder, keyboard shortcuts, palette search, theming, dialog focus handling, the main components and route guards. ESLint and the tests run in CI.

## The sample target API

`sample-api/` is an e-commerce API used as the test target. It has 4 bugs that can be switched on or off:

1. `negative_quantity_allowed` accepts negative item quantities at checkout instead of rejecting them with 422.
2. `unhandled_500_on_user_not_found` crashes with a 500 instead of returning 404 for unknown users.
3. `broken_schema_on_products` returns each product's `price` as a string instead of a number, which breaks the documented schema.
4. `auth_bypass_on_orders` accepts orders without an authentication token.

The first one isn't in the contract, which sets no minimum for quantity. The agent finds it from the QA guideline about counts, and marks the test for a person to confirm.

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

Data lives in SQLite and resets whenever the service restarts, so every visitor starts clean. Free services sleep after 15 minutes without visitors, and the next visit has to wait up to a minute. The [`keep-demo-awake`](.github/workflows/keep-demo-awake.yml) GitHub Action is scheduled to call `/healthz` every 12 minutes, but GitHub starts scheduled jobs late, in practice every few hours, so the demo does fall asleep between visits. If your Render URL differs from `https://devpilot-ai-omkz.onrender.com`, set a repository variable `LIVE_DEMO_URL`.

### Option 2: replay demo on GitHub Pages (free, never sleeps)

On every push, the [`pages`](.github/workflows/pages.yml) workflow starts the real backend in CI, lets the agent test the sample API, records every response with [`scripts/capture_replay.py`](scripts/capture_replay.py), and publishes a static build of the dashboard that plays the recording back. Visitors can browse runs, inspect failures, open reports and "launch" the agent on one endpoint or the whole API, which replays the events of a real recorded run. Everything in it came from the real system.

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
- Uploaded specs are untrusted. Schemas are expanded within a size limit, regular expressions run with a time limit, `$ref`s to other hosts are never fetched, and generated payloads are bounded.
- Hardening: a strict CORS allowlist, security headers and CSP, upload size limits, input validation, an SSRF allowlist (`ALLOWED_TARGET_HOSTS`) for test targets, generic error messages with details only in server logs, and tokens kept out of logs.
- Dependency checks: CI runs `pip-audit` and `npm audit` on every push, and runs the test suite on both SQLite and PostgreSQL.
- Sample API: its four defect toggles are intentional vulnerabilities for demos. Its admin routes require an admin token, and its seed account passwords (in `sample-api/app/database.py`) are public test credentials. In the live demo it runs inside the backend at `/sample-api` and only holds throwaway data.

## Project structure

```
├── backend/
│   ├── app/
│   │   ├── agent/             # LangGraph workflow, HTTP executor, real IDs, read-back checks, failure types
│   │   ├── api/routes/        # REST endpoints (projects, specs, knowledge, generation, workflow, execution)
│   │   ├── db/                # SQLAlchemy async session & database models
│   │   ├── cli.py             # The command line and its reports
│   │   ├── ingestion/         # OpenAPI 3 and Swagger 2 parser
│   │   ├── llm/               # Groq provider, offline contract-based test generator, prompts
│   │   ├── models/            # SQLAlchemy 2.0 ORM models
│   │   ├── rag/               # Embeddings, database-backed vector search & retrieval benchmark
│   │   ├── schemas/           # Pydantic v2 declarative schemas
│   │   ├── services/          # Runs (foreground and background), generation, reports, demo mode
│   │   ├── templates/         # Offline standalone HTML report Jinja2 template
│   │   └── validation/        # Contract coverage, schema checks, test validation, deduplication
│   ├── alembic/               # Database migrations
│   └── tests/                 # Unit & integration tests (233 tests)
├── frontend/                  # React 19 + TypeScript + React Router + Vite dashboard
│   ├── src/
│   │   ├── pages/             # Landing, Overview, Endpoints, Knowledge, Run agent, Runs
│   │   ├── components/        # Coverage view, test inspector, live log, command palette, dialogs
│   │   ├── lib/               # Routes, keyboard shortcuts, theming, toasts, cURL and evidence parsing
│   │   ├── state/             # Session and workspace data
│   │   ├── services/          # Typed API client and the replay data source
│   │   └── types/             # TypeScript contract definitions
├── benchmark/                 # Hotel booking API with 38 injected bugs, the runner and its results
├── sample-api/                # Target e-commerce API with toggleable defect injection hooks
│   └── tests/                 # Target API tests (45 tests)
├── sample-data/               # Sample OpenAPI specs, QA guidelines, and historical bug reports
├── docs/                      # README screenshots, demo GIF and walkthrough video
├── scripts/
│   ├── devpilot.py            # Test an API from the command line
│   ├── run_tests.py           # Unified test runner across backend and target API
│   └── capture_replay.py      # Records a real demo session for the GitHub Pages replay
├── action.yml                 # The GitHub Action
└── render.yaml                # Live demo on Render (one Python process, no Docker)
```

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE).
