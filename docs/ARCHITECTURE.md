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

## 6. Local LLM deployment notes (measured)

The deterministic generators keep the system fully operable offline, but
local inference was also exercised end-to-end via llama.cpp
(`llama-server`, build 11669, CUDA) serving a 3B-parameter Q4_K_M GGUF
model on an NVIDIA GTX 1650 (4 GB VRAM):

- **Throughput / latency:** ≈29 tokens/second generation. Because the
  model's chat template preserves reasoning output, commands typically
  took 20–60 seconds (singleton parse ≈21 s; grounded multi-action parse
  ≈47 s in live API tests).
- **Grammar-schema fallback:** the strict `response_format: json_schema`
  constraint was rejected by this model's template (*"Unexpected empty
  grammar stack"* from the GBNF sampler). The backend therefore retries
  unconstrained on HTTP 400, relying on prompt instruction plus regex
  JSON extraction (`clean_json_text`) and Pydantic validation — a
  graceful-degradation path that keeps llama.cpp usable without
  structured-output guarantees.
- **Reasoning-channel handling:** when generation stops inside the
  reasoning channel, `content` can be empty while the answer sits in
  `reasoning_content`; the client now reads that channel as a fallback
  and allows up to 2048 output tokens.
- **Benchmark outcome (same model, `--cloud` config against
  `localhost:8080`):** single-event parser 50% fully-correct
  (intent 75%, type 100%, ≈49 s avg); multi-action parser 70%
  fully-correct (sequence 70%, count 90%, IDs 100% grounded, ≈57 s avg).
  Raw results: `backend/benchmarks/results/nlp_benchmark_20261213-234225.csv`.
  One multi-action case truncated mid-JSON at the token cap and fell
  back — a known small-model limitation, mitigated by the confirmation
  preview (no action executes unreviewed).

### 6.1 Model comparison: reasoning (Nanbeige4.3-3B) vs. instruct (Qwen3-4B-Instruct-2507)

The same benchmark was re-run with Qwen3-4B-Instruct-2507 Q4_K_M
(`bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF`, non-thinking instruct
variant) on the same hardware and prompts
(`nlp_benchmark_20261214-010938.csv`):

| Parser | Metric | Nanbeige4.3-3B (reasoning) | Qwen3-4B-Instruct-2507 |
|---|---|---|---|
| Single-event (n=12) | Fully correct | 50.0% | 41.7% |
| | Intent accuracy | 75% | **92%** |
| | Type accuracy | 100% | 83% |
| | Avg. latency | 48.7 s | **2.9 s** |
| Multi-action (n=10) | Fully correct | 70% | **90%** |
| | Sequence match | 70% | **90%** |
| | ID grounding | 100% | **100%** |
| | Avg. latency | 56.7 s | **9.8 s** |

Interpretation:

- **Latency dominates the comparison.** The instruct model answers
  directly (no `<think>` channel), so mean latency drops 6–17× and the
  empty-`content` / token-cap failure modes disappear.
- **Multi-action accuracy improves** (70% → 90% fully correct; the only
  miss was a grounded reschedule that emitted `create_schedule`
  instead — still previewed, still harmless). Batch creation, grounded
  delete, plan generation, balancing, and semester actions all passed.
- **Single-event "fully correct" drops slightly (50% → 41.7%)** — but
  inspection shows the misses are benign: five are priority upgrades
  (medium → high) with correct intent/type/times, one is an invalid
  enum value (`meeting` instead of `event`, rejected downstream), and
  one misclassifies a schedule as a task. Field-complete parses remain
  100% (`has_times`, clean titles).
- Qwen3-4B-Instruct-2507 is therefore the recommended local backend for
  interactive use; the reasoning model is retained in the benchmark as
  the accuracy/latency trade-off baseline.
