# Web-Based AI-Assisted Schedule Management System with Smart Study Planning

A full-stack thesis project for student time management that separates language understanding from deterministic scheduling: an LLM translates natural-language intent and decomposes study topics, while deterministic algorithms handle conflict detection, slot allocation, and workload balancing.

## Features

- **Interactive Calendar & Conflict Detection:** Week and month views with drag-and-drop rescheduling (`class`, `exam`, `event`, `study`). Overlaps trigger HTTP 409 with up to three conflict-free 30-minute-resolution alternatives, optional force override, and logging to the `conflicts` table.
- **Natural-Language Commands:** Translates plain-English prompts into grounded, previewable actions (`create_schedule`, `create_task`, `delete_schedule`, `reschedule_schedule`, `generate_study_plan`, `balance_workload`, `add_semester_event`, `distribute_semester`), validating all referenced IDs against the user's data.
- **Smart Study Planner:** Breaks tasks into sequential subtopics and schedules conflict-free sessions (max 2/day, 09:00–21:00) before the deadline, mirrored directly onto the calendar.
- **Workload Balancer:** Evaluates 7-day daily density (5-hour overload threshold) and relocates flexible `study`/`event` blocks to lighter days (lowest priority first) while keeping `class` and `exam` blocks fixed. Supports `dry_run` previews.
- **Semester Planner:** Evaluates milestone clusters per ISO week, flagging weeks with two or more deadlines as high-risk on a colour-coded timeline and pre-emptively distributing preparatory study sessions.

## Tech Stack

| Component | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 8, FullCalendar 6 |
| Backend | Python 3.12, FastAPI 0.115, SQLAlchemy 2.0 (async), Pydantic 2 |
| Database | PostgreSQL 16 (Docker Compose) |
| Authentication | JWT (HS256), bcrypt |
| AI Providers | Ollama (`llama3.1:8b`), llama.cpp (`llama-server`), OpenAI-compatible cloud APIs |
| Testing | pytest (unit & API integration), custom NLP benchmark harness |

## Quick Start

**Prerequisites:** Docker & Docker Compose, Python 3.11+, Node.js 18+.

1. **Database**

   ```bash
   docker compose up -d
   ```

2. **Backend**

   ```bash
   cd backend
   python -m venv venv
   # Windows: venv\Scripts\activate  |  macOS/Linux: source venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --port 8000
   ```

   *(On Windows PowerShell, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first if script activation is blocked.)*

3. **Frontend**

   ```bash
   cd ../frontend
   npm install
   npm run dev
   ```

Open **`http://localhost:5173`**.

**Configuration:** Copy `.env.example` into `backend/.env` to override defaults. `DEMO_MODE=true` (default) seeds a demonstration account and permits unauthenticated access for evaluation; set `DEMO_MODE=false` to require JWT authentication on all routes.

## AI Providers

The AI layer is provider-agnostic and falls back to deterministic templates when offline. Settings entered in the UI's **AI Settings** panel are sent via `X-LLM-Api-Key`, `X-LLM-Base-Url`, and `X-LLM-Model` headers and override server defaults per request.

| Provider | Endpoint | Setup |
|---|---|---|
| Ollama *(default)* | `http://localhost:11434` | `ollama pull llama3.1:8b` |
| llama.cpp | `http://localhost:8080/v1` | `llama-server -m <model.gguf> --port 8080 -ngl 99 --ctx-size 4096` |
| Cloud API | Provider-specific | Any OpenAI-compatible `/chat/completions` endpoint |

## Testing & Benchmarks

Run the 12 automated unit and integration tests:

```bash
cd backend
pytest
```

Run the NLP evaluation harness (outputs CSV results to `backend/benchmarks/results/`):

```bash
python -m benchmarks.nlp_benchmark
python -m benchmarks.nlp_benchmark --cloud \
    --base-url http://localhost:8080/v1 \
    --api-key llama-local \
    --model <gguf-filename>
```

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — System architecture and design rationale
- [`docs/ERD.md`](docs/ERD.md) — Entity-relationship diagram and schema notes
- [`docs/API.md`](docs/API.md) — Complete REST API reference

## Demo Credentials

Seeded automatically when `DEMO_MODE=true` (or register a new account via the **JWT Account** button):

- **Email:** `student@unideb.hu`
- **Password:** `thesis2026`
