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
from app.services.ai_nlp import parse_natural_language_command  # noqa: E402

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
                "prompt": prompt,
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
