# System Architecture

The system is a three-tier web application with an LLM-agnostic AI layer.
The browser never talks to the database or the LLM directly: all AI calls
are proxied through the FastAPI backend, which keeps provider keys
configurable per user (sent as `X-LLM-*` headers from the UI's AI Settings
panel) and lets the app degrade gracefully when no model is reachable.

## Diagram (Mermaid)

```mermaid
flowchart LR
    subgraph Client["Browser — React 19 + Vite"]
        UI["App.tsx<br/>Calendar · Study Planner<br/>Workload · Semester tabs"]
        FC["FullCalendar<br/>drag-and-drop"]
        UI --- FC
    end

    subgraph Server["Backend — Python + FastAPI"]
        API["REST API (main.py)<br/>JWT auth · schedules · tasks<br/>study plans · workload · semester"]
        CD["Conflict Detector<br/>(deterministic intervals)"]
        SP["Study Planner<br/>slot allocation · workload<br/>balancing · semester risk"]
        NLP["NLP Parser<br/>structured-output prompts"]
        API --> CD
        API --> SP
        API --> NLP
    end

    subgraph Data["Database — PostgreSQL 16"]
        DB[("users · tasks · schedules<br/>study_plans · study_sessions<br/>semester_plans · semester_events · conflicts")]
    end

    subgraph AI["LLM layer (LLM-agnostic)"]
        OL["Ollama (local)<br/>llama3.1:8b / mistral"]
        CL["Cloud API<br/>OpenAI-compatible endpoint"]
    end

    UI -->|"JSON + Bearer JWT<br/>+ X-LLM-* headers"| API
    API --> DB
    NLP -->|"Ollama /api/chat (format=schema)<br/>or /chat/completions"| OL
    NLP --> CL
    SP -->|"subtopic generation"| OL
    SP --> CL
```

## Layer responsibilities

| Layer | Technology | Responsibilities |
|---|---|---|
| Frontend | React + TypeScript + FullCalendar | Calendar UI (week/month), drag-and-drop rescheduling with conflict revert, NLP input bar with parse preview, study-plan dashboard, workload cards, semester timeline |
| Backend | Python + FastAPI + SQLAlchemy async | REST API, JWT authentication (bcrypt password hashing), conflict engine, study-slot allocation, workload balancing, semester risk evaluation, AI proxying |
| Database | PostgreSQL 16 (Docker) | Users, tasks, schedules, study plans/sessions, semester plans/events, conflicts |
| AI layer | Ollama or OpenAI-compatible cloud | NLP command parsing (structured JSON output), exam-topic breakdown into subtopics; deterministic offline fallbacks when unreachable |

## Design decisions worth defending

1. **Deterministic core, probabilistic edge.** Overlap detection, slot
   allocation, and workload rebalancing are pure algorithms over the
   schedule intervals — explainable and unit-testable. The LLM is used
   only where judgement/language is needed: parsing free text and
   breaking a topic into subtopics. (The proposal's "AI conflict
   detection" is therefore implemented, and documented, as a
   deterministic engine plus LLM features elsewhere.)

2. **LLM-agnostic by headers.** The active provider is resolved per
   request: `X-LLM-Api-Key` / `X-LLM-Base-Url` / `X-LLM-Model` headers
   from the UI override the server-side `LLM_PROVIDER` setting. This
   supported the evaluation benchmark (offline vs. Ollama vs. cloud)
   without code changes.

3. **Offline-first degradation.** NLP parsing and subtopic generation
   catch all provider errors and fall back to template-based results,
   so the thesis demo never hard-fails without a model server.

4. **409-with-suggestions conflict protocol.** Schedule creation/moves
   that overlap return HTTP 409 containing the conflicting events and
   up to three conflict-free alternative slots; the client offers
   "move to suggestion" or "force anyway". The attempt is persisted in
   the `conflicts` table for auditability.

5. **Priority-aware workload balancing.** Daily loads above 5 hours are
   relieved by relocating the lowest-priority flexible (`study`/`event`)
   blocks first; `class`/`exam` blocks are never moved automatically.
