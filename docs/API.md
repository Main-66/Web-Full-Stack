# API Reference

Base URL: `http://localhost:8000`. All endpoints except auth require
`Authorization: Bearer <JWT>` when `DEMO_MODE=false`; in demo mode
(default) unauthenticated requests fall back to the seeded demo account.
AI endpoints optionally accept `X-LLM-Api-Key`, `X-LLM-Base-Url`,
`X-LLM-Model` headers to override the server-side LLM configuration.

## Authentication

| Method | Path | Description |
|---|---|---|
| POST | `/api/auth/register` | Register; body `{name, email, password}` → `{access_token, token_type, user}` |
| POST | `/api/auth/login` | Login; body `{email, password}` → same token response |

## Schedules & conflict engine

| Method | Path | Description |
|---|---|---|
| GET | `/api/schedules` | List the user's schedules, ordered by start time |
| POST | `/api/schedules` | Create `{title, type, priority, start_time, end_time, force}`. On overlap (and `force=false`) returns **409** with `{message, conflicting_events, suggested_resolutions}` and persists a `conflicts` row |
| PATCH | `/api/schedules/{id}` | Move `{start_time, end_time, force}`; same 409 protocol |
| DELETE | `/api/schedules/{id}` | Delete a schedule |

`type`: `class | exam | event | study`. `priority`: `low | medium | high`
(used by the workload balancer).

## Tasks & NLP

| Method | Path | Description |
|---|---|---|
| GET | `/api/tasks` | List tasks ordered by deadline |
| POST | `/api/tasks` | Create `{title, description, priority, estimated_hours, deadline}` |
| DELETE | `/api/tasks/{id}` | Delete a task |
| POST | `/api/ai/parse` | Parse a natural-language command `{prompt}` → structured `{intent_type, title, event_type, priority, start_time, end_time, estimated_hours}` (falls back offline) |
| POST | `/api/ai/test` | Connectivity check for the configured LLM (Ollama `/api/tags` or cloud `/chat/completions`) |

## Study plans

| Method | Path | Description |
|---|---|---|
| POST | `/api/study-plans/generate` | Body `{task_id}`. LLM (or offline fallback) breaks the task into subtopics; sessions are allocated into conflict-free slots (≤2/day, 09:00–21:00, before the deadline) and mirrored as `type=study` calendar blocks |
| GET | `/api/study-plans` | List plans with their sessions |
| PATCH | `/api/study-sessions/{id}/toggle` | Flip a session's `completed` flag |

## Workload balancing

| Method | Path | Description |
|---|---|---|
| GET | `/api/workload/summary` | Next-7-days daily load `{date, total_hours, event_count, overloaded}` (overload threshold 5 h/day) |
| POST | `/api/workload/balance` | Relocate lowest-priority flexible blocks off overloaded days; returns `{moved_events_count, details, daily_summary}` |

## Semester planner

| Method | Path | Description |
|---|---|---|
| POST | `/api/semester-plans` | Create `{semester_start, semester_end}` |
| GET | `/api/semester-plans` | List plans with events and computed `high_risk_weeks` (≥2 deadlines in one ISO week) |
| POST | `/api/semester-events` | Add `{semester_plan_id, title, type, date}`; risk levels re-evaluated |
| POST | `/api/semester-plans/{id}/distribute` | For high/medium-risk events, generate prep subtopics and allocate study blocks into free slots |
| DELETE | `/api/semester-events/{id}` | Delete a milestone |
| DELETE | `/api/semester-plans/{id}` | Delete a plan |
