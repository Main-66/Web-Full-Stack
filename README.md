# Web-Based AI-Assisted Schedule Management System with Smart Study Planning

A full-stack thesis project: an interactive calendar with deterministic
conflict detection, natural-language task entry powered by an LLM-agnostic
AI layer (local Ollama or any OpenAI-compatible cloud API), an AI study-plan
generator that breaks exam topics into subtopics and auto-schedules them
into free calendar slots, a weekly workload balancer, and a semester
planner that flags high-risk deadline weeks and pre-distributes study load.

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 19 + TypeScript + Vite, FullCalendar |
| Backend | Python + FastAPI, SQLAlchemy (async), JWT auth (bcrypt) |
| Database | PostgreSQL 16 (Docker) |
| AI layer | LLM-agnostic — Ollama (LLaMA 3.1 / Mistral) or OpenAI-compatible cloud APIs, switchable at runtime from the UI's AI Settings panel |

## Quick start

Windows PowerShell first (only needed once per terminal):

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

**1. Database**

```bash
docker compose up -d
```

**2. Backend**

```bash
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Optional: copy `..\.env.example` values into a `backend\.env` file to
override secrets/LLM settings. With `DEMO_MODE=true` (default), the app
works with no login at all; set it to `false` to require JWT auth.

**3. Frontend**

```bash
cd frontend
npm install
npm run dev
```

Open **`http://localhost:5173`** — works offline even if Ollama isn't running
(the AI features fall back to deterministic generators).

## Demo account

| Field | Value |
|---|---|
| Email | `student@unideb.hu` |
| Password | `thesis2026` |

Use the **JWT Account** button (top right) to sign in, or just use the
app without logging in while `DEMO_MODE=true`.

## AI behaviour

- **Ollama (default):** `LLM_PROVIDER=ollama`, model `llama3.1:8b` at
  `http://localhost:11434`. Requires a running Ollama instance with the
  model pulled (`ollama pull llama3.1:8b`).
- **Cloud:** any OpenAI-compatible endpoint. Paste base URL / API key /
  model into the in-app **AI Settings** panel (sent per-request as
  `X-LLM-*` headers) or set `CLOUD_*` in the environment.
- **Offline:** if no LLM responds, NLP parsing and study-plan generation
  fall back to deterministic templates, so the app never hard-fails.

## Tests & benchmark

```bash
cd backend
pip install -r requirements.txt
pytest            # unit + API integration tests (SQLite, no Docker needed)
python -m benchmarks.nlp_benchmark   # NLP accuracy/latency benchmark -> CSV
```

## Documentation

See [`docs/`](docs/) for the architecture diagram, ERD, and API reference
used in the thesis document.
