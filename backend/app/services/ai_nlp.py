import httpx
from datetime import datetime, timedelta
from app.config import settings
from app.schemas import NLPParsedOutput, NLPActionsOutput

def clean_json_text(text: str) -> str:
    text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text

def validate_base_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError("Base URL must start with http:// or https://")
    return cleaned

async def _call_llm_json(system_prompt: str, user_prompt: str, schema_model, api_key=None, base_url=None, model=None, temperature=0.1):
    """Shared LLM call: Ollama structured output, or OpenAI-compatible cloud.
    Returns the validated Pydantic model. Raises on any provider/parse error
    so callers can apply their own deterministic fallbacks."""
    schema = schema_model.model_json_schema()
    use_cloud = bool(api_key) or settings.LLM_PROVIDER != "ollama"
    active_key = api_key or settings.CLOUD_API_KEY
    active_base = validate_base_url(base_url or settings.CLOUD_BASE_URL)
    active_model = model or settings.CLOUD_MODEL

    async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
        if not use_cloud:
            response = await client.post(
                f"{settings.OLLAMA_BASE_URL}/api/chat",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "format": schema,
                    "stream": False,
                    "options": {"temperature": temperature}
                }
            )
            response.raise_for_status()
            raw_json = response.json()["message"]["content"]
            return schema_model.model_validate_json(clean_json_text(raw_json))
        else:
            payload = {
                "model": active_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                "temperature": temperature,
                # Keep local models from rambling past the JSON (small models
                # in reasoning mode can burn hundreds of tokens pre-answer).
                "max_tokens": 2048,
            }
            headers = {
                "Authorization": f"Bearer {active_key}",
                "HTTP-Referer": "http://localhost:5173",
                "X-Title": "Thesis App"
            }
            try:
                response = await client.post(
                    f"{active_base}/chat/completions",
                    headers=headers,
                    json={
                        **payload,
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {
                                "name": schema_model.__name__,
                                "schema": schema,
                                "strict": True,
                            },
                        },
                    }
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as schema_err:
                # llama.cpp grammar sampler can reject strict schemas for some
                # chat templates ("Unexpected empty grammar stack"). Retry
                # without the constraint; the instruction + regex extraction
                # below still yields valid JSON for capable models.
                if schema_err.response.status_code != 400:
                    raise
                print(f"!!! json_schema rejected ({schema_err.response.status_code}); retrying unconstrained")
                response = await client.post(
                    f"{active_base}/chat/completions",
                    headers=headers,
                    json=payload
                )
                response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            raw_json = message.get("content") or ""
            if not raw_json.strip():
                # Reasoning-style templates (e.g. Nanbeige) can leave content
                # empty when generation stops inside reasoning_content.
                raw_json = message.get("reasoning_content") or ""
            return schema_model.model_validate_json(clean_json_text(raw_json))

async def parse_natural_language_command(
    user_prompt: str,
    api_key: str = None,
    base_url: str = None,
    model: str = None
) -> NLPParsedOutput:
    """Legacy single-event parser (kept for the benchmark + unit tests)."""
    now = datetime.now().replace(second=0, microsecond=0)

    system_prompt = (
        f"You are a calendar scheduling parser. Current reference time is {now.isoformat()} ({now.strftime('%A')}). "
        "Convert the user's natural language command into a JSON object with EXACTLY these keys:\n"
        "- intent_type: 'schedule' or 'task'\n"
        "- title: a concise string (e.g., 'Database Study')\n"
        "- event_type: 'class', 'exam', 'event', or 'study'\n"
        "- priority: 'low', 'medium', or 'high'\n"
        "- start_time: ISO 8601 string (YYYY-MM-DDTHH:MM:SS)\n"
        "- end_time: ISO 8601 string (YYYY-MM-DDTHH:MM:SS)\n"
        "- estimated_hours: float (e.g., 2.0)\n"
        "Calculate exact dates relative to the reference time. "
        "CRITICAL: Return ONLY raw JSON. Do NOT wrap it in markdown or add conversational text."
    )

    try:
        return await _call_llm_json(
            system_prompt, user_prompt, NLPParsedOutput,
            api_key=api_key, base_url=base_url, model=model, temperature=0.1,
        )
    except Exception as e:
        print(f"!!! NLP LLM API Error: {e}")

        fallback_start = (now + timedelta(hours=1)).replace(minute=0)
        fallback_end = fallback_start + timedelta(hours=2)
        return NLPParsedOutput(
            intent_type="schedule",
            title=f"{user_prompt} (Offline Fallback)",
            event_type="study",
            priority="medium",
            start_time=fallback_start.isoformat(),
            end_time=fallback_end.isoformat(),
            estimated_hours=2.0
        )

async def parse_natural_language_actions(
    user_prompt: str,
    schedules_context: str = "",
    tasks_context: str = "",
    api_key: str = None,
    base_url: str = None,
    model: str = None
) -> NLPActionsOutput:
    """Multi-action parser: translates one plain-English command into a list
    of typed, whitelisted actions grounded in the user's real schedules and
    tasks. The backend validates every referenced ID against the user's data
    and the UI previews all actions before execution.

    Falls back deterministically to a single create_schedule action when no
    LLM is reachable, so the feature degrades instead of failing.
    """
    now = datetime.now().replace(second=0, microsecond=0)

    system_prompt = (
        f"You are a calendar command parser. Current reference time is {now.isoformat()} ({now.strftime('%A')}).\n"
        "Convert the user's command into a JSON object with keys 'actions' (list) and 'summary' (string).\n"
        "Each action object MUST have action_type and these fields (use \"\" or defaults when not applicable): "
        "title, event_type ('class'|'exam'|'event'|'study'), priority ('low'|'medium'|'high'), "
        "start_time, end_time (ISO 8601 YYYY-MM-DDTHH:MM:SS), estimated_hours (float), "
        "target_schedule_id, target_schedule_title, target_task_id, target_task_title, "
        "semester_event_type ('exam'|'midterm'|'project'|'deadline').\n"
        "Valid action_type values:\n"
        "- create_schedule: make a timed calendar event (requires title, start_time, end_time)\n"
        "- create_task: make a deadline task (requires title, end_time as the deadline, estimated_hours)\n"
        "- delete_schedule: cancel an existing event — copy its EXACT id from EXISTING SCHEDULES into target_schedule_id and its title into target_schedule_title\n"
        "- reschedule_schedule: move an existing event — target_schedule_id/title as above, plus new start_time/end_time\n"
        "- generate_study_plan: build an AI study plan — copy the task EXACT id from EXISTING TASKS into target_task_id and its title into target_task_title\n"
        "- balance_workload: even out an overloaded week (no extra fields needed)\n"
        "- add_semester_event: add a semester milestone (requires title, end_time as the milestone date, semester_event_type)\n"
        "- distribute_semester: spread study load for high-risk semester weeks (no extra fields needed)\n"
        "Rules: one action per request. Multiple requests in the command => multiple actions, in order. "
        "For deletions/reschedules/study plans, ONLY reference ids that appear in the context below; never invent ids. "
        "If a request is ambiguous (matches nothing or several items), still emit the best single action — "
        "the system will ask the user to confirm. Calculate relative dates from the reference time. "
        "Return ONLY raw JSON, no markdown.\n"
        f"EXISTING SCHEDULES (next 14 days):\n{schedules_context or '(none)'}\n"
        f"EXISTING TASKS:\n{tasks_context or '(none)'}"
    )

    try:
        return await _call_llm_json(
            system_prompt, user_prompt, NLPActionsOutput,
            api_key=api_key, base_url=base_url, model=model, temperature=0.1,
        )
    except Exception as e:
        print(f"!!! NLP Actions LLM API Error: {e}")

        fallback_start = (now + timedelta(hours=1)).replace(minute=0)
        fallback_end = fallback_start + timedelta(hours=2)
        return NLPActionsOutput(
            actions=[
                {
                    "action_type": "create_schedule",
                    "title": f"{user_prompt} (Offline Fallback)",
                    "event_type": "study",
                    "priority": "medium",
                    "start_time": fallback_start.isoformat(),
                    "end_time": fallback_end.isoformat(),
                    "estimated_hours": 2.0,
                }
            ],
            summary="Offline fallback: created a single study block from your command.",
        )
