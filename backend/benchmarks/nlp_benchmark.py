"""NLP parsing benchmark: gold prompts x LLM configurations.

Measures intent/title/time extraction accuracy and latency for the
natural-language command parser across:
  1. offline fallback (no LLM reachable)
  2. local Ollama (default config)
  3. a cloud OpenAI-compatible endpoint (only if a key is supplied)

Usage:
  python -m benchmarks.nlp_benchmark                 # offline + ollama
  python -m benchmarks.nlp_benchmark --cloud         # also try cloud config
  python -m benchmarks.nlp_benchmark --backend-url http://localhost:8000

Writes results to benchmarks/results/nlp_benchmark_{timestamp}.csv and
prints a summary table. The CSV is the artefact used in the thesis
evaluation chapter.
"""
import argparse
import asyncio
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.schemas import NLPParsedOutput  # noqa: E402
from app.services.ai_nlp import parse_natural_language_actions, parse_natural_language_command  # noqa: E402

# Minimal grounding context so grounded prompts (delete/reschedule/plan)
# are measurable in the benchmark.
BENCH_SCHEDULES = (
    "- id=bench-sched-1 | 'Algorithms Lecture' [class] 2026-12-14T10:00:00 -> 2026-12-14T12:00:00\n"
    "- id=bench-sched-2 | 'Databases Lecture' [class] 2026-12-15T09:00:00 -> 2026-12-15T11:00:00\n"
    "- id=bench-sched-3 | 'Evening Study Block' [study] 2026-12-13T19:00:00 -> 2026-12-13T21:00:00"
)
BENCH_TASKS = (
    "- id=bench-task-1 | 'Database Systems Final' [high] deadline 2026-12-20T09:00:00, 6.0h"
)

# Gold set: prompt -> expected intent / type / priority (times are fuzzy:
# we only check that a parseable time was produced, since relative dates
# depend on "now" at run time).
GOLD = [
    ("Schedule a 2-hour study block before Friday's exam at 14:00", "schedule", "study", "medium"),
    ("Add a Databases lecture tomorrow from 10 to 12", "schedule", "class", "medium"),
    ("I have an Algorithms exam on Monday at 9am, high priority", "schedule", "exam", "high"),
    ("Create a task to finish the OS assignment by Sunday, about 3 hours", "task", "study", "medium"),
    ("Remind me to submit the thesis proposal by the end of next week", "task", "study", "medium"),
    ("Book a 90-minute deep-work session today at 18:00", "schedule", "study", "medium"),
    ("Add my weekly team meeting on Wednesday 15:00-16:00", "schedule", "event", "medium"),
    ("Study for the Networks final for 4 hours before Thursday", "task", "study", "medium"),
    ("Schedule a low priority revision session tomorrow morning", "schedule", "study", "low"),
    ("Urgent: prepare the presentation for tomorrow's 11:00 class", "schedule", "study", "high"),
    ("Plan a 1-hour review session right after the 13:00 lecture today", "schedule", "study", "medium"),
    ("I need to revise Linear Algebra for 2 hours before the exam on Friday", "task", "study", "medium"),
]

# Action gold set for the grounded multi-action parser (parse-actions).
# (prompt, expected action_types in order, category)
GOLD_ACTIONS = [
    ("Add OS lecture tomorrow 10-12 and a 2-hour DB revision at 14:00", ["create_schedule", "create_schedule"], "batch-create"),
    ("Cancel my Algorithms Lecture tomorrow", ["delete_schedule"], "grounded-delete"),
    ("Move my Databases lecture to Friday 9am", ["reschedule_schedule"], "grounded-reschedule"),
    ("Make a study plan for my Database Systems Final task", ["generate_study_plan"], "generate-plan"),
    ("Balance this week's workload please", ["balance_workload"], "balance"),
    ("Even out my overloaded days", ["balance_workload"], "balance"),
    ("Add an Algorithms midterm to my semester on Oct 20", ["add_semester_event"], "semester-add"),
    ("Spread prep sessions before my high-risk exam week", ["distribute_semester"], "semester-distribute"),
    ("Book a 1-hour revision today at 18:00 and cancel the evening study block", ["create_schedule", "delete_schedule"], "mixed"),
    ("Schedule a low priority review tomorrow morning", ["create_schedule"], "single-create"),
]


def score(result: NLPParsedOutput, expected_intent: str, expected_type: str, expected_priority: str):
    checks = {
        "intent": result.intent_type == expected_intent,
        "type": result.event_type == expected_type,
        "priority": result.priority == expected_priority,
        "has_times": bool(result.start_time and result.end_time),
        "clean_title": "Offline Fallback" not in result.title,
    }
    return checks


async def run_config(name: str, **kwargs):
    rows = []
    for prompt, intent, etype, prio in GOLD:
        t0 = time.perf_counter()
        try:
            result = await parse_natural_language_command(prompt, **kwargs)
            checks = score(result, intent, etype, prio)
            error = ""
        except Exception as exc:  # parser is designed not to raise; record anyway
            result = None
            checks = {k: False for k in ("intent", "type", "priority", "has_times", "clean_title")}
            error = str(exc)[:120]
        latency = time.perf_counter() - t0
        rows.append(
            {
                "config": name,
                "benchmark": "single",
                "category": "single-event",
                "prompt": prompt,
                "expected_sequence": intent,
                "got_sequence": (result.intent_type if result else ""),
                "expected_intent": intent,
                "got_intent": result.intent_type if result else "",
                "expected_type": etype,
                "got_type": result.event_type if result else "",
                "expected_priority": prio,
                "got_priority": result.priority if result else "",
                "got_title": result.title if result else "",
                "start_time": result.start_time if result else "",
                "end_time": result.end_time if result else "",
                "latency_s": round(latency, 3),
                "error": error,
                **{f"check_{k}": v for k, v in checks.items()},
                "all_correct": all(checks.values()),
            }
        )
    return rows


async def run_actions_config(name: str, **kwargs):
    """Benchmark the grounded multi-action parser: action-type sequence
    match, count match, and whether referenced IDs exist in the context."""
    rows = []
    for prompt, expected_types, category in GOLD_ACTIONS:
        t0 = time.perf_counter()
        try:
            result = await parse_natural_language_actions(
                prompt,
                schedules_context=BENCH_SCHEDULES,
                tasks_context=BENCH_TASKS,
                **kwargs,
            )
            got_types = [a.action_type for a in result.actions]
            checks = {
                "types_match": got_types == expected_types,
                "count_match": len(got_types) == len(expected_types),
                "ids_grounded": all(
                    (a.target_schedule_id in ("", "bench-sched-1", "bench-sched-2", "bench-sched-3"))
                    and (a.target_task_id in ("", "bench-task-1"))
                    for a in result.actions
                ),
                "clean_titles": all("Offline Fallback" not in a.title for a in result.actions),
            }
            error = ""
        except Exception as exc:
            result = None
            got_types = []
            checks = {k: False for k in ("types_match", "count_match", "ids_grounded", "clean_titles")}
            error = str(exc)[:120]
        latency = time.perf_counter() - t0
        rows.append(
            {
                "config": f"{name}-actions",
                "benchmark": "actions",
                "category": category,
                "prompt": prompt,
                "expected_sequence": ",".join(expected_types),
                "got_sequence": ",".join(got_types),
                "expected_intent": "",
                "got_intent": "",
                "expected_type": "",
                "got_type": "",
                "expected_priority": "",
                "got_priority": "",
                "got_title": (result.actions[0].title if result and result.actions else ""),
                "start_time": "",
                "end_time": "",
                "latency_s": round(latency, 3),
                "error": error,
                "check_intent": checks["types_match"],
                "check_type": checks["count_match"],
                "check_priority": checks["ids_grounded"],
                "check_has_times": checks["clean_titles"],
                "check_clean_title": all(checks.values()),
                "all_correct": all(checks.values()),
            }
        )
    return rows


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", action="store_true", help="also benchmark the cloud-configured parser")
    parser.add_argument("--base-url", default="", help="cloud base URL (OpenAI-compatible)")
    parser.add_argument("--api-key", default="", help="cloud API key")
    parser.add_argument("--model", default="", help="cloud model name")
    args = parser.parse_args()

    configs = [
        ("offline-fallback", {"api_key": "invalid", "base_url": "not-a-url", "model": "offline"}),
        ("ollama-local", {}),
    ]
    if args.cloud:
        configs.append(
            (
                "cloud",
                {"api_key": args.api_key or "test", "base_url": args.base_url, "model": args.model},
            )
        )

    all_rows = []
    for name, kwargs in configs:
        print(f"Running config: {name} ...")
        all_rows.extend(await run_config(name, **kwargs))

    for name, kwargs in configs:
        print(f"Running actions config: {name} ...")
        all_rows.extend(await run_actions_config(name, **kwargs))

    out_dir = Path(__file__).resolve().parent / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"nlp_benchmark_{stamp}.csv"
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\nWrote {out_path} ({len(all_rows)} rows)")

    # Summary
    print("\n--- Summary (accuracy per check) ---")
    by_config: dict[str, list[dict]] = {}
    for row in all_rows:
        by_config.setdefault(row["config"], []).append(row)
    for name, rows in by_config.items():
        n = len(rows)
        acc = {k: sum(r[f"check_{k}"] for r in rows) / n * 100 for k in ("intent", "type", "priority", "has_times", "clean_title")}
        full = sum(r["all_correct"] for r in rows) / n * 100
        avg_lat = sum(r["latency_s"] for r in rows) / n
        print(
            f"{name:18s} n={n:2d}  all-correct={full:5.1f}%  "
            + "  ".join(f"{k}={v:.0f}%" for k, v in acc.items())
            + f"  avg_latency={avg_lat:.2f}s"
        )


if __name__ == "__main__":
    asyncio.run(main())
