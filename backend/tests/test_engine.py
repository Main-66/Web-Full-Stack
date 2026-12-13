import asyncio
from datetime import datetime, timedelta

from app.models import Schedule, SemesterEvent
from app.schemas import SubtopicItem
from app.services.ai_nlp import parse_natural_language_command
from app.services.conflict_detector import find_overlapping_schedules, suggest_resolution_slots
from app.services.study_planner import (
    allocate_study_slots,
    balance_weekly_workload,
    compute_daily_summary,
    evaluate_semester_risks,
)

def test_conflict_detection_identifies_overlap():
    existing = [
        Schedule(
            id="1",
            title="Algorithms Lecture",
            type="class",
            start_time=datetime(2026, 11, 10, 10, 0),
            end_time=datetime(2026, 11, 10, 12, 0),
        )
    ]
    overlaps = find_overlapping_schedules(
        existing,
        datetime(2026, 11, 10, 11, 0),
        datetime(2026, 11, 10, 13, 0),
    )
    assert len(overlaps) == 1
    assert overlaps[0].title == "Algorithms Lecture"

def test_resolution_suggestions_are_conflict_free():
    existing = [
        Schedule(
            id="1",
            title="Algorithms Lecture",
            type="class",
            start_time=datetime(2026, 11, 10, 10, 0),
            end_time=datetime(2026, 11, 10, 12, 0),
        )
    ]
    suggestions = suggest_resolution_slots(
        existing,
        datetime(2026, 11, 10, 10, 0),
        datetime(2026, 11, 10, 12, 0),
    )
    assert len(suggestions) == 3
    assert suggestions[0].start_time >= datetime(2026, 11, 10, 12, 0)


def _today_at(hour):
    return datetime.now().replace(hour=hour, minute=0, second=0, microsecond=0)


def test_workload_balancer_moves_lowest_priority_first():
    """On an overloaded day the balancer must relocate the low-priority
    flexible block before touching the high-priority one."""
    today = datetime.now().date()
    base = _today_at(9)
    schedules = [
        Schedule(id="1", title="Low priority study", type="study", priority="low",
                 start_time=base, end_time=base + timedelta(hours=2)),
        Schedule(id="2", title="High priority study", type="study", priority="high",
                 start_time=base + timedelta(hours=2), end_time=base + timedelta(hours=4)),
        Schedule(id="3", title="Second low priority study", type="study", priority="low",
                 start_time=base + timedelta(hours=4), end_time=base + timedelta(hours=6)),
    ]
    moved, logs = balance_weekly_workload(schedules, daily_max_hours=5.0)
    assert moved >= 1
    by_title = {s.title: s for s in schedules}
    # At least one low-priority block must have left today; the high-priority
    # block must still be on today's date.
    assert by_title["High priority study"].start_time.date() == today
    moved_titles = [s.title for s in schedules if s.start_time.date() != today]
    assert moved_titles and all("priority study" not in t or "Low" in t or "Second low" in t for t in moved_titles)
    assert logs  # relocation is explained to the user


def test_compute_daily_summary_flags_overload():
    base = _today_at(9)
    schedules = [
        Schedule(id="1", title="Long study", type="study",
                 start_time=base, end_time=base + timedelta(hours=6)),
    ]
    summary = compute_daily_summary(schedules, daily_max_hours=5.0)
    assert summary[0].total_hours == 6.0
    assert summary[0].overloaded is True
    assert summary[1].total_hours == 0.0


def test_semester_risk_flags_overlapping_week():
    # Two deadlines in the same ISO week -> both high risk, one banner line.
    events = [
        SemesterEvent(title="Algorithms Midterm", type="exam", date=datetime(2026, 10, 5, 10, 0)),
        SemesterEvent(title="Database Project", type="project", date=datetime(2026, 10, 7, 10, 0)),
        SemesterEvent(title="OS Final", type="exam", date=datetime(2026, 11, 2, 10, 0)),
    ]
    high_risk_weeks = evaluate_semester_risks(events)
    assert len(high_risk_weeks) == 1
    assert events[0].risk_level == "high"
    assert events[1].risk_level == "high"
    assert events[2].risk_level == "medium"  # lone exam -> medium


def test_allocate_study_slots_respects_conflicts_and_deadline():
    deadline = datetime.now() + timedelta(days=3)
    existing = [
        Schedule(id="1", title="Morning Lecture", type="class",
                 start_time=_today_at(9), end_time=_today_at(12)),
    ]
    subtopics = [
        SubtopicItem(topic="Graphs", duration_minutes=60),
        SubtopicItem(topic="Trees", duration_minutes=60),
    ]
    placed = allocate_study_slots(existing, subtopics, deadline)
    assert len(placed) == 2
    for sub, start, end in placed:
        assert end - start == timedelta(minutes=sub.duration_minutes)
        assert find_overlapping_schedules(existing, start, end) == []


def test_nlp_falls_back_offline_when_llm_unreachable():
    """With an invalid cloud base URL the parser must not raise — it returns
    the deterministic offline fallback so the UI keeps working offline."""
    result = asyncio.run(
        parse_natural_language_command(
            "Schedule a 2-hour study block before Friday's exam",
            api_key="test-key",
            base_url="not-a-valid-url",
            model="test-model",
        )
    )
    assert result.intent_type == "schedule"
    assert "Offline Fallback" in result.title
    assert result.estimated_hours == 2.0