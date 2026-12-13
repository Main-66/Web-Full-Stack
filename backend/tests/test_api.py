"""API integration tests against a temporary in-memory SQLite database.

These exercise the HTTP layer (auth, conflict flow, task/study-plan flow)
without needing Docker/PostgreSQL. They use FastAPI's TestClient and
dependency overrides to swap the async Postgres session for SQLite.
"""
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Uuid
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import main as app_main
from app import models
from app.database import get_db
from app.main import app

# SQLite has no native UUID type; swap the Postgres UUID columns to
# SQLAlchemy's generic Uuid type (stores as CHAR(32) on SQLite, with proper
# uuid.UUID bind/result processing) so the same declarative models work.
for _table in models.Base.metadata.tables.values():
    for _col in _table.columns:
        if isinstance(_col.type, PG_UUID):
            _col.type = Uuid()


@pytest.fixture()
def client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    async def _init():
        async with engine.begin() as conn:
            await conn.run_sync(models.Base.metadata.create_all)

    import asyncio

    asyncio.run(_init())
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    # The app's startup event creates tables + seeds the demo user on the
    # real Postgres engine; replace it with a no-op for the SQLite tests.
    async def _noop_startup():
        return None

    monkeypatch.setattr(app_main, "startup_event", _noop_startup)
    app.router.on_startup.clear()
    app.router.on_startup.append(_noop_startup)

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.clear()


vc = None  # silence linters about unused imports in some editors


def _register(client):
    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    res = client.post(
        "/api/auth/register",
        json={"name": "Test Student", "email": email, "password": "secret123"},
    )
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def test_register_and_login(client):
    token = _register(client)
    assert token

    bad = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrong"},
    )
    assert bad.status_code == 401


def test_schedule_conflict_409_and_force(client):
    token = _register(client)
    headers = {"Authorization": f"Bearer {token}"}
    start = (datetime.now() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)

    first = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "title": "Algorithms Lecture",
            "type": "class",
            "priority": "high",
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=2)).isoformat(),
        },
    )
    assert first.status_code == 200, first.text
    assert first.json()["priority"] == "high"

    # Overlapping create without force -> 409 with suggestions.
    conflict = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "title": "Overlapping Study",
            "type": "study",
            "start_time": (start + timedelta(hours=1)).isoformat(),
            "end_time": (start + timedelta(hours=3)).isoformat(),
        },
    )
    assert conflict.status_code == 409
    body = conflict.json()
    assert body["conflicting_events"]
    assert body["suggested_resolutions"]

    # Forced create succeeds despite the overlap.
    forced = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "title": "Overlapping Study",
            "type": "study",
            "force": True,
            "start_time": (start + timedelta(hours=1)).isoformat(),
            "end_time": (start + timedelta(hours=3)).isoformat(),
        },
    )
    assert forced.status_code == 200, forced.text


def test_task_and_study_plan_flow_offline(client):
    """Study-plan generation must work end-to-end with the offline fallback
    (no Ollama / cloud key configured), producing calendar blocks."""
    token = _register(client)
    headers = {"Authorization": f"Bearer {token}"}
    deadline = (datetime.now() + timedelta(days=5)).replace(second=0, microsecond=0)

    task_res = client.post(
        "/api/tasks",
        headers=headers,
        json={
            "title": "Database Systems Final",
            "description": "Normalization, transactions, indexing",
            "priority": "high",
            "estimated_hours": 4.0,
            "deadline": deadline.isoformat(),
        },
    )
    assert task_res.status_code == 200, task_res.text
    task_id = task_res.json()["id"]

    plan_res = client.post("/api/study-plans/generate", headers=headers, json={"task_id": task_id})
    assert plan_res.status_code == 200, plan_res.text
    plan = plan_res.json()
    assert plan["task_title"] == "Database Systems Final"
    assert len(plan["sessions"]) >= 2

    schedules = client.get("/api/schedules", headers=headers)
    assert schedules.status_code == 200
    study_blocks = [s for s in schedules.json() if s["type"] == "study"]
    assert len(study_blocks) == len(plan["sessions"])


def test_parse_actions_validates_grounded_ids(client, monkeypatch):
    """The grounded parser endpoint must drop actions referencing unknown
    or other-users' IDs, and cap the action list — the LLM's output is
    never trusted blindly."""
    from app.schemas import NLPActionsOutput, NLPAction

    token = _register(client)
    headers = {"Authorization": f"Bearer {token}"}
    start = (datetime.now() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    created = client.post(
        "/api/schedules",
        headers=headers,
        json={
            "title": "Algorithms Lecture",
            "type": "class",
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=2)).isoformat(),
        },
    )
    assert created.status_code == 200, created.text
    real_id = created.json()["id"]

    async def fake_parse(prompt, schedules_context="", tasks_context="", **kwargs):
        return NLPActionsOutput(
            actions=[
                NLPAction(action_type="delete_schedule", target_schedule_id=real_id, target_schedule_title="Algorithms Lecture"),
                NLPAction(action_type="delete_schedule", target_schedule_id="00000000-0000-0000-0000-000000000000", target_schedule_title="Ghost"),
                NLPAction(action_type="generate_study_plan", target_task_id="11111111-1111-1111-1111-111111111111", target_task_title="Nope"),
                NLPAction(action_type="nuke_everything"),
            ],
            summary="test",
        )

    monkeypatch.setattr(app_main, "parse_natural_language_actions", fake_parse)
    res = client.post("/api/ai/parse-actions", headers=headers, json={"prompt": "cancel my lecture"})
    assert res.status_code == 200, res.text
    actions = res.json()["actions"]
    assert len(actions) == 1
    assert actions[0]["action_type"] == "delete_schedule"
    assert actions[0]["target_schedule_id"] == real_id


def test_workload_balance_dry_run_does_not_persist(client):
    """dry_run=True must preview moves without changing stored schedules;
    dry_run=False (the default) applies them."""
    token = _register(client)
    headers = {"Authorization": f"Bearer {token}"}
    today = datetime.now().date()
    base = datetime.combine(today, datetime.min.time()).replace(hour=9)

    # 6 hours of flexible study blocks today -> overloaded (>5h cap)
    for i in range(3):
        res = client.post(
            "/api/schedules",
            headers=headers,
            json={
                "title": f"Study block {i}",
                "type": "study",
                "priority": "low",
                "start_time": (base + timedelta(hours=2 * i)).isoformat(),
                "end_time": (base + timedelta(hours=2 * i + 2)).isoformat(),
            },
        )
        assert res.status_code == 200, res.text

    before = client.get("/api/schedules", headers=headers).json()
    before_times = {(s["title"], s["start_time"]) for s in before}

    dry = client.post("/api/workload/balance", headers=headers, json={"dry_run": True})
    assert dry.status_code == 200, dry.text
    assert dry.json()["moved_events_count"] >= 1

    after_dry = client.get("/api/schedules", headers=headers).json()
    after_times = {(s["title"], s["start_time"]) for s in after_dry}
    assert before_times == after_times, "dry run must not persist any moves"

    applied = client.post("/api/workload/balance", headers=headers, json={"dry_run": False})
    assert applied.status_code == 200, applied.text
    after_apply = client.get("/api/schedules", headers=headers).json()
    assert {(s["title"], s["start_time"]) for s in after_apply} != before_times
