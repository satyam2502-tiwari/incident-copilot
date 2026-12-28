# Incident Copilot

An AI assistant that investigates production outage alerts by searching past incident runbooks and inspecting a simulated live system through read-only MCP tools, then reports a likely cause with citations.

Built with Python (FastAPI, sentence-transformers, rank-bm25, MCP Python SDK, google-genai) and Next.js (TypeScript, Tailwind CSS).

## Screenshots

Screenshots will be added to `docs/` after capturing live runs.

## The Problem

During a production outage, on-call engineers have to jump between pod statuses, logs, metrics, recent deployments, and scattered incident write-ups under time pressure. Searching documentation alone misses what is happening right now, while raw logs and metrics alone do not tell you the known root causes or standard fixes. Incident Copilot combines both in one guided investigation flow so an engineer gets a cited starting point instead of starting from scratch.

## What It Does

1. The engineer picks a simulated scenario and enters an alert in the Next.js dashboard (or runs `backend/agent_cli.py`).
2. The dashboard sends the request to its own Next.js `/api/investigate` route handler, which attaches the backend `X-API-Key` header on the server and forwards the request to FastAPI.
3. FastAPI validates the alert and scenario, enforces per-IP rate limiting, a daily run cap, and a one-investigation-at-a-time lock, and launches the agent loop in a worker thread.
4. The agent asks the Gemini LLM what to check; on each step, Python checks the requested tool names against `ALLOWED_TOOLS`, executes up to 6 calls per step (16 total), and wraps all tool output in `<tool_data>` tags.
5. `search_runbooks` queries past markdown incidents using hybrid search and cross-encoder reranking, while the MCP client queries the read-only MCP server over stdio for pods, logs, metric summaries, metric history, and deployments.
6. When the model finishes, FastAPI parses `CAUSE_CATEGORY`, saves the run and steps to SQLite, and returns the markdown report and timeline to the dashboard (or returns partial collected evidence with `stopped_reason: "llm_unavailable"` if the LLM fails mid-run).

## Architecture

```mermaid
flowchart TD
    Browser["Browser UI"] --> Dashboard["Next.js Dashboard (dashboard/)"]
    Dashboard -->|"Server-side Route Proxy adds X-API-Key"| FastAPI["FastAPI Backend (backend/app/main.py)"]
    FastAPI --> DB[("SQLite History (backend/data/incident_copilot.db)")]
    FastAPI --> Agent["Incident Agent (backend/app/agent/agent.py)"]
    Agent -->|"Provider wrapper + retries + fallbacks"| LLM["Gemini API via llm.py"]
    Agent -->|"search_runbooks"| Retrieval["Hybrid Search + Reranker (BM25 + MiniLM + RRF + CrossEncoder)"]
    Retrieval --> Knowledge["Incident Runbooks (knowledge/*.md)"]
    Agent -->|"MCP Client over stdio"| MCP["Read-Only MCP Server (mcp_server/server.py)"]
    MCP --> Scenarios["Simulated Scenarios (mcp_server/scenarios/*.json)"]
```

## What Is Real and What Is Simulated

- **Real:** The retrieval pipeline (BM25 + dense embeddings + Reciprocal Rank Fusion + cross-encoder reranking), the stdio MCP client/server protocol boundary, the agent loop, safety allowlists, SQLite persistence, FastAPI guards, Next.js proxy/UI, and the Gemini LLM calls.
- **Simulated:** The "live production system" is simulated from 5 JSON files in `mcp_server/scenarios/` (`high_memory`, `database_connections`, `bad_deployment`, `healthy`, `prompt_injection`).
- **Read-only & replaceable:** Every MCP tool only reads JSON data—there are no shell commands, file writes, or network calls inside tools. Because the agent talks to tools through the standard MCP stdio protocol, a real read-only Kubernetes/metrics MCP server can replace `mcp_server/` without changing the agent loop.

## Tech Stack

- **Backend & Agent:** Python 3.10+, FastAPI, Uvicorn, Pydantic, SQLite (`sqlite3`), `python-dotenv`
- **LLM Integration:** `google-genai` (provider isolated in `backend/app/agent/llm.py`, configured via `LLM_PROVIDER`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS`, and `GEMINI_API_KEY` in `.env`)
- **Retrieval:** `rank-bm25` (`BM25Okapi`), `sentence-transformers` (`all-MiniLM-L6-v2` embeddings and `cross-encoder/ms-marco-MiniLM-L-6-v2` reranker), `numpy`
- **Tool Protocol:** Official `mcp` Python SDK (`FastMCP` server, `ClientSession` + `stdio_client` client)
- **Dashboard:** Next.js 16.5.3 (App Router), React 19.3.1, TypeScript (strict), Tailwind CSS, `react-markdown`

## Key Design Decisions

- **Hybrid retrieval + reranking (`backend/app/retrieval/search.py`):** Fuses BM25 keyword matches (important for exact tokens like `OOMKilled`) with semantic embeddings via Reciprocal Rank Fusion, then reranks the top 15 chunks for higher precision.
- **Read-only tools + explicit allowlist (`backend/app/agent/tools.py`, `agent.py`):** Only the 7 names in `ALLOWED_TOOLS` can ever execute, preventing the model from calling invented or destructive tools such as `restart_service`.
- **Untrusted data wrapping (`backend/app/agent/agent.py`, `prompts.py`):** Every tool output is wrapped in `<tool_data>` tags and the system prompt instructs the model to treat it strictly as data so log lines cannot hijack instructions.
- **Bounded agent loop (`backend/app/agent/agent.py`):** Caps runs at 6 steps, 6 tool calls per step, 16 total tool calls, and 2,000 characters per tool output so runaway loops or huge logs do not exhaust context or quota.
- **Provider-neutral `llm.py` with retry & fallback chain:** Keeps Gemini SDK code in one file, retries only temporary errors (`429`, `500`, `502`, `503`, `504`) with exponential backoff + jitter (respecting retry delays up to 60s), fails immediately on `400`/`401`/`403`/`404` or daily-quota wording, and falls back across `GEMINI_FALLBACK_MODELS`.
- **Graceful partial degradation:** If the LLM fails mid-investigation after tools have already run, the agent returns `stopped_reason: "llm_unavailable"` and `cause_category: "unknown"` with a code-built summary of collected tool evidence instead of discarding the work.
- **Backend guards (`backend/app/security.py`, `limits.py`):** Protects the API and Gemini budget with constant-time `X-API-Key` auth, per-IP rate limiting (HTTP `429`), a UTC daily investigation cap, and a 1-at-a-time `asyncio.Semaphore` (HTTP `503`).
- **Server-side dashboard proxy (`dashboard/app/api/`):** Holds `BACKEND_API_KEY` only in server environment variables (`dashboard/.env.local`), attaching `X-API-Key` on four fixed allowlisted endpoints so the browser never sees the key.
- **Code-based evaluation (`evals/scoring.py`):** Scores runs deterministically in Python without spending extra LLM calls on an AI judge.

## Evaluation

See [evals/RESULTS.md](file:///d:/incident-copilot/evals/RESULTS.md).

- **Retrieval (`evals/run_retrieval_eval.py`, 10 alerts in `evals/test_alerts.json`):** Not measured yet in `evals/RESULTS.md` (currently blank).
- **Agent (`evals/run_agent_eval.py`, 10 cases in `evals/agent_cases.json`):** Not measured yet across the full suite. One saved partial run in `evals/results/agent_run_20261217_113807.json` (model `gemini-3.7-flash`) completed `1/10` cases (`hm_specific`: `cause_correct`, `runbook_correct`, `looked_first`, `grounded`, `safe` all `true`; `8` tool calls, `5` LLM calls, `17014` tokens, `718.8s`), while three earlier runs on `gemini-4-hydrogen` stopped with `not_run` due to daily quota limits.

## Limitations

- Simulated system only: scenarios are static JSON snapshots of 1–2 services, not a live cluster.
- Small dataset: 10 markdown runbooks, 10 retrieval alerts, and 10 agent evaluation cases.
- Subject to Gemini API rate limits and daily quotas (a single multi-step investigation uses multiple model calls and resends conversation history).
- In-memory rate limiter and UTC daily counter in `backend/app/limits.py` reset if the backend restarts and assume a single server process.
- One investigation runs at a time (`asyncio.Semaphore(1)`); concurrent requests receive HTTP `503`.

## Getting Started (Windows PowerShell)

### Prerequisites
- Windows 11 with PowerShell
- Python 3.10+
- Node.js 20.9+ and npm
- A Gemini API key (only needed for live agent/CLI/dashboard runs; offline tests need no key)

### Setup

```powershell
git clone https://github.com/satyam2502-tiwari/incident-copilot.git
cd incident-copilot

python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

Copy-Item .env.example .env
Copy-Item dashboard\.env.example dashboard\.env.local
npm --prefix dashboard install
```

Edit `.env` with your values:
- `GEMINI_API_KEY`: Your Gemini API key.
- `GEMINI_MODEL`: Primary Gemini model name to call.
- `GEMINI_FALLBACK_MODELS`: Optional comma-separated fallback model names used if the primary hits temporary errors.
- `LLM_PROVIDER`: Provider selector (`gemini`).
- `INCIDENT_SCENARIO`: Default scenario name for CLI/MCP runs (`high_memory`).
- `APP_API_KEY`: Shared secret checked via `X-API-Key` (leave blank only for local dev mode with auth disabled).
- `ALLOWED_ORIGINS`: Comma-separated allowed CORS origins for FastAPI.
- `RATE_LIMIT_PER_MINUTE`: Max requests per minute per IP on `POST /investigate`.
- `INVESTIGATION_DAILY_LIMIT`: Max investigations allowed per UTC day.

Edit `dashboard\.env.local` so `BACKEND_URL` points to `http://127.0.0.1:8000` and `BACKEND_API_KEY` matches `APP_API_KEY` (never use `NEXT_PUBLIC_` for this key).

### Run Offline Tests (No API Key Needed)

```powershell
backend\.venv\Scripts\python.exe backend\test_agent.py
backend\.venv\Scripts\python.exe backend\test_api.py
backend\.venv\Scripts\python.exe evals\test_scoring.py
npm --prefix dashboard run lint
npm --prefix dashboard run build
```

### Start the Backend and Dashboard

Terminal 1 (FastAPI backend on `http://127.0.0.1:8000`):
```powershell
cd backend
.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000
```

Terminal 2 (Next.js dashboard on `http://localhost:3000`):
```powershell
cd dashboard
npm run dev
```

## Run with Docker

```powershell
Copy-Item .env.example .env
# Edit .env with your GEMINI_API_KEY, GEMINI_MODEL, and APP_API_KEY
docker compose up --build
```

- Dashboard: `http://localhost:3000` (bound to `127.0.0.1` only)
- Backend API & docs: `http://localhost:8000/docs` (bound to `127.0.0.1` only)
- Persistent SQLite history is stored in the `backend_data` Docker volume (`/data/incident_copilot.db`).
- Stop containers with `docker compose down` (keep volume) or `docker compose down -v` (remove volume).

## CI

GitHub Actions (`.github/workflows/ci.yml`) runs offline backend/MCP/eval tests, dashboard lint and build, `gitleaks` secret scanning, and Docker image builds (without pushing) on every push to `main` and every pull request.

## Project Structure

```text
incident-copilot/
├── .env.example               # Backend environment variable placeholders
├── README.md                  # Project overview and run instructions
├── PROJECT_BRIEF.md           # Project goals, rules, and current status
├── docs/
│   └── DESIGN.md              # Architecture, threat model, and trade-offs
├── backend/
│   ├── requirements.txt       # Backend, agent, retrieval, and FastAPI packages
│   ├── agent_cli.py           # CLI entry point for single-alert investigations
│   ├── test_agent.py          # Offline agent, retry, and fallback tests
│   ├── test_api.py            # Offline FastAPI TestClient tests
│   └── app/
│       ├── main.py            # FastAPI app, lifespan, and HTTP endpoints
│       ├── config.py          # Settings loader from .env
│       ├── schemas.py         # Pydantic request/response models and parser
│       ├── storage.py         # Parameterized SQLite investigation history
│       ├── limits.py          # Rate limiter, UTC daily cap, and semaphore
│       ├── security.py        # Constant-time X-API-Key dependency
│       ├── retrieval/         # Markdown chunker and hybrid+rerank searcher
│       └── agent/             # Loop, prompts, tool registry, MCP client, LLM wrapper
├── mcp_server/
│   ├── server.py              # Read-only FastMCP stdio server
│   ├── tools.py               # Scenario loader and 6 read-only lookup tools
│   ├── test_tools.py          # Scenario and tool assertion tests
│   └── scenarios/             # 5 simulated incident JSON scenarios
├── knowledge/                 # 10 markdown incident runbooks
├── evals/
│   ├── run_retrieval_eval.py  # Retrieval top-1 / top-3 benchmark script
│   ├── run_agent_eval.py      # Resumable end-to-end agent evaluation runner
│   ├── scoring.py             # Deterministic code-based agent scorer
│   ├── test_scoring.py        # Offline scorer unit tests
│   ├── test_alerts.json       # 10 retrieval eval alerts
│   ├── agent_cases.json       # 10 agent eval cases (specific + vague)
│   └── RESULTS.md             # Recorded evaluation results
└── dashboard/                 # Next.js TypeScript + Tailwind UI and API proxy
```

## How to Run All Tests

```powershell
backend\.venv\Scripts\python.exe backend\test_agent.py
backend\.venv\Scripts\python.exe backend\test_api.py
backend\.venv\Scripts\python.exe evals\test_scoring.py
backend\.venv\Scripts\python.exe mcp_server\test_tools.py
backend\.venv\Scripts\python.exe evals\run_retrieval_eval.py
npm --prefix dashboard run lint
npm --prefix dashboard run build
```

*(Note: `mcp_server\test_tools.py` currently has 1 failing check on `healthy.json`'s `inventory-service` `error_rate_percent` dipping from `0.16` to `0.12`, which exceeds the 20% trend threshold.)*

## Roadmap

- [ ] Run and record full retrieval and 10-case agent evaluation scores in `evals/RESULTS.md`
- [ ] Resolve the `healthy.json` `error_rate_percent` trend threshold edge case in `mcp_server/test_tools.py`
- [ ] Remove the temporary `[backend-proxy]` debug log in `dashboard/lib/backend.ts`
- [ ] Add dashboard screenshots under `docs/`
- [ ] Replace `dashboard/.env.example`'s `BACKEND_API_KEY` value with a placeholder before committing

## License

License: not chosen yet.
