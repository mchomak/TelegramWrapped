"""Reproducible, synthetic-only benchmark for registered analytics."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta
import json
import random
import time
import tracemalloc
from zoneinfo import ZoneInfo

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.models import AnalysisConfig, Message, MessageKey
from telegram_wrapped.analytics.registry import compute_all
from telegram_wrapped.analytics.registry import METRIC_DEFINITIONS
from telegram_wrapped.analytics.quantitative import compute_quantitative
from telegram_wrapped.analytics.habits import compute_habits
from telegram_wrapped.analytics.media_reactions import compute_media_reactions
from telegram_wrapped.analytics.lexical import compute_lexical


SEED = 20261226
BASE = datetime(2025, 12, 1, tzinfo=ZoneInfo("Europe/Moscow"))
KINDS = ("text", "text", "text", "voice_message", "audio", "video_message", "video", "photo", "sticker", "document", "animation")
TEXTS = ("Привет как дела", "Очень хорошо сегодня 👍", "Ахаха спасибо тебе", "быстро обсудим проект и планы")


def make_messages(count: int, seed: int = SEED) -> tuple[Message, ...]:
    rng = random.Random(seed)
    messages = []
    for index in range(count):
        kind = KINDS[index % len(KINDS)]
        spoken = kind in {"voice_message", "audio", "video_message", "video"} and index % 4 != 0
        stamp = BASE + timedelta(seconds=index * 19)
        metadata = {}
        if kind == "sticker":
            metadata = {"sticker_id": f"sticker-{index % 17}", "sticker_set_id": f"pack-{index % 4}"}
        elif kind == "animation":
            metadata = {"file_id": f"gif-{index % 23}"}
        messages.append(Message(
            key=MessageKey("synthetic-account", "synthetic-chat", index + 1),
            actor_id=f"user-{index % 2}",
            actor_name=f"Synthetic {index % 2}",
            chat_type="private",
            timestamp=stamp,
            timestamp_precision="second",
            message_type=kind,
            written_text=rng.choice(TEXTS) if kind == "text" else "",
            spoken_text=("говорим вместе synthetic test" if spoken else ""),
            asr_status="completed" if spoken else ("skipped" if kind in {"voice_message", "audio", "video_message", "video"} else None),
            duration_seconds=float(4 + index % 47) if kind in {"voice_message", "audio", "video_message", "video"} else None,
            media_size_bytes=1000 + (index % 8192) if kind in {"photo", "video", "video_message", "sticker", "document", "animation", "audio", "voice_message"} else None,
            media_type=kind if kind != "text" else None,
            media_mime_type="application/pdf" if kind == "document" else None,
            metadata=metadata,
        ))
    return tuple(messages)


def benchmark_one(count: int) -> dict:
    tracemalloc.start()
    generation_start = time.perf_counter()
    generated = make_messages(count)
    generation_seconds = time.perf_counter() - generation_start
    _, generation_peak = tracemalloc.get_traced_memory()

    context_start = time.perf_counter()
    context = AnalysisContext.from_messages(generated, AnalysisConfig())
    context_seconds = time.perf_counter() - context_start
    _, context_peak = tracemalloc.get_traced_memory()
    del generated

    tracemalloc.reset_peak()
    start = time.perf_counter()
    result = compute_all(context)
    elapsed = time.perf_counter() - start
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    statuses = Counter(item.status.value for item in result.values())
    level_12 = Counter(item.status.value for metric_id, item in result.items()
                       if METRIC_DEFINITIONS[metric_id].level <= 2)
    return {
        "messages": count,
        "generation_seconds": round(generation_seconds, 6),
        "context_preparation_seconds": round(context_seconds, 6),
        "elapsed_seconds": round(elapsed, 6),
        "total_seconds": round(generation_seconds + context_seconds + elapsed, 6),
        "peak_tracemalloc_bytes_generation": generation_peak,
        "peak_tracemalloc_bytes_context_preparation": context_peak,
        "peak_tracemalloc_bytes_during_compute_all": peak,
        "peak_tracemalloc_bytes_overall": max(generation_peak, context_peak, peak),
        "input_messages": context.coverage.input_messages,
        "retained_messages": context.coverage.retained_messages,
        "outside_period_messages": context.coverage.outside_period_messages,
        "excluded_service_messages": context.coverage.excluded_service_messages,
        "duplicate_copies": context.coverage.duplicate_copies,
        "dated_fraction": context.coverage.dated_fraction,
        "period_coverage_complete": context.coverage.period_coverage_complete,
        "coverage_by_chat": [
            {"account_id": item.account_id, "chat_id": item.chat_id,
             "declared": item.declared, "window_complete": item.window_complete,
             "covers_period": item.covers_period,
             "complete_period": item.complete_period}
            for item in context.coverage.coverage_by_chat
        ],
        "date_range": {
            "first": min(message.timestamp for message in context.messages if message.timestamp).isoformat()
                     if any(message.timestamp for message in context.messages) else None,
            "last": max(message.timestamp for message in context.messages if message.timestamp).isoformat()
                    if any(message.timestamp for message in context.messages) else None,
        },
        "metric_results": len(result),
        "status_counts": dict(sorted(statuses.items())),
        "levels_1_2_status_counts": dict(sorted(level_12.items())),
        "synthetic_seed": SEED,
        "complete_compute_all": True,
    }


def benchmark_groups(count: int) -> dict:
    context = AnalysisContext.from_messages(make_messages(count), AnalysisConfig())
    groups = (compute_quantitative, compute_habits, compute_media_reactions, compute_lexical)
    measured = {}
    for calculate in groups:
        tracemalloc.start()
        start = time.perf_counter()
        results = calculate(context)
        elapsed = time.perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        measured[calculate.__name__] = {
            "elapsed_seconds": round(elapsed, 6),
            "peak_tracemalloc_bytes": peak,
            "metric_results": len(results),
            "status_counts": dict(sorted(Counter(item.status.value for item in results.values()).items())),
            "complete_group": True,
        }
    return {"messages": count, "groups": measured, "synthetic_seed": SEED}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[10_000, 100_000, 200_000])
    parser.add_argument("--groups-only", action="store_true", help="measure each category separately")
    args = parser.parse_args()
    if any(size < 1 for size in args.sizes):
        parser.error("sizes must be positive")
    measure = benchmark_groups if args.groups_only else benchmark_one
    results = []
    for size in args.sizes:
        try:
            results.append(measure(size))
        except Exception as error:
            results.append({"messages": size, "complete_compute_all": False,
                            "error_type": type(error).__name__, "error": str(error)})
    print(json.dumps({"seed": SEED, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
