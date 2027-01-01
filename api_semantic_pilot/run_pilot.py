"""Offline estimate or sequential DeepSeek experiment on a fixed Telegram slice."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dataset import ROOT, compact_json, read_slice
from deepseek import OFF_PEAK, PRICE_DATE, PRICING_SOURCE, api_key, call, cost, estimate, usage_counts
from experiments import (
    LIMITS, MAP, MAP_LIMITS, OUTPUT_LIMIT, REDUCE_INPUT_BYTES, SYSTEM, VARIANTS,
    candidate_input, direct_input, grouped, map_batches, payload, validate,
)

RESULTS = Path(__file__).resolve().parent / "results"


def usd(value):
    return float(round(value, 8))


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    temporary.replace(path)


def prepare(data, variants):
    groups = grouped(data.rows)
    rows = {row["id"]: row for row in data.rows}
    sessions = {row["id"]: number for number, group in enumerate(groups, 1) for row in group}
    period_note = (f"Период: {data.manifest['start']} — {data.manifest['end_exclusive']}, "
                   f"конец исключён, зона {data.manifest['timezone']}. Поле d содержит день этого месяца.\n")
    jobs = []
    for variant in variants:
        if variant.pipeline == "direct":
            requests = [("direct", period_note + direct_input(groups, variant), set(rows), LIMITS)]
        else:
            requests = [
                (f"map_{index:02}",
                 period_note + MAP + "\nreply_context=" + compact_json(context) + "\nДанные:\n" + payload(batch, variant),
                 allowed, MAP_LIMITS)
                for index, (batch, allowed, context) in enumerate(map_batches(groups, rows), 1)
            ]
        estimates = [estimate(variant, len(prompt.encode("utf-8"))) for _, prompt, _, _ in requests]
        if variant.pipeline == "map_reduce":
            estimates.append(estimate(variant, REDUCE_INPUT_BYTES))
        jobs.append((variant, requests, estimates))
    return rows, sessions, jobs


def plan_report(data, sessions, jobs):
    return {
        "slice": data.manifest,
        "session_count": len(set(sessions.values())),
        "pricing": {"checked_on": PRICE_DATE, "url": PRICING_SOURCE, "off_peak_per_million": OFF_PEAK},
        "max_output_tokens_per_request": OUTPUT_LIMIT,
        "variants": [
            {
                **asdict(variant),
                "requests": len(estimates),
                **{key: sum(item[key] for item in estimates)
                   for key in ("input_tokens_heuristic", "input_tokens_reserved")},
                **{key: usd(sum(item[key] for item in estimates))
                   for key in ("off_peak_usd", "peak_usd", "reserve_peak_usd")},
            }
            for variant, _, estimates in jobs
        ],
    }


class Ledger:
    def __init__(self, path, budget):
        self.path = path
        self.budget = budget
        self.committed = Decimal(0)
        self.records = []

    def save(self):
        write_json(self.path, {"budget_usd": usd(self.budget),
                              "committed_peak_usd": usd(self.committed), "requests": self.records})

    def request(self, variant, name, prompt, key):
        reserve = estimate(variant, len(prompt.encode("utf-8")))["reserve_peak_usd"]
        if self.committed + reserve > self.budget:
            return {"status": "budget_limit"}, None
        self.committed += reserve
        record = {"variant": variant.name, "stage": name,
                  "request_sha256": hashlib.sha256((SYSTEM + "\n" + prompt).encode()).hexdigest(),
                  "reserve_peak_usd": usd(reserve), "status": "pending"}
        self.records.append(record)
        self.save()
        response, latency = call(variant, prompt, key)
        if not isinstance(response, dict):
            response = {"error": "invalid_response"}
        record["seconds"] = latency
        counts = usage_counts(response.get("usage"))
        if counts:
            miss, hit, output = counts
            usage = response["usage"]
            priced = cost(variant.model, miss, hit, output)
            uncached = cost(variant.model, miss + hit, 0, output)
            self.committed += priced * 2 - reserve
            details = usage.get("completion_tokens_details") or {}
            record.update({"input_miss": miss, "input_hit": hit, "output": output,
                           "reasoning_tokens": details.get("reasoning_tokens") if isinstance(details, dict) else None,
                           "estimated_off_peak_usd": usd(priced), "estimated_peak_usd": usd(priced * 2),
                           "without_cache_off_peak_usd": usd(uncached), "without_cache_peak_usd": usd(uncached * 2)})
        record["returned_model"] = response.get("model")
        record["request_id"] = response.get("id")
        record["system_fingerprint"] = response.get("system_fingerprint")
        error = response.get("error")
        record["status"] = "received"
        if error is not None:
            record["status"] = error if isinstance(error, str) and re.fullmatch(r"http_\d{3}|transport_or_invalid_response", error) else "api_error"
        self.save()
        return record, response


def execute(ledger, key, variant, stage, prompt, allowed, limits, rows, sessions, candidates=None):
    record, response = ledger.request(variant, stage, prompt, key)
    if response is None or record["status"] != "received":
        return {"error": record["status"]}, None
    try:
        choice = response["choices"][0]
        content = choice["message"].get("content")
        reason = choice.get("finish_reason")
    except (KeyError, IndexError, TypeError, AttributeError):
        return {"error": "invalid_api_envelope"}, None
    if reason != "stop":
        return {"error": "incomplete_response", "finish_reason": reason, "raw_response": content}, None
    if not isinstance(content, str) or not content.strip():
        return {"error": "empty_response"}, None
    try:
        decoded = json.loads(content)
        json.dumps(decoded, allow_nan=False)
    except ValueError:
        return {"error": "invalid_json", "raw_response": content}, None
    try:
        report, rejected = validate(decoded, rows, allowed, sessions, limits, candidates)
    except ValueError as exc:
        return {"error": str(exc), "unvalidated_response": decoded}, None
    return {"report": report, "rejected": rejected}, report


def run_variant(ledger, key, variant, requests, rows, sessions, path):
    result = {"variant": asdict(variant), "status": "in_progress", "stages": {}}
    outputs = []
    for stage, prompt, allowed, limits in requests:
        detail, report = execute(ledger, key, variant, stage, prompt, allowed, limits, rows, sessions)
        result["stages"][stage] = detail
        write_json(path, result)
        if report is None:
            result.update(status="failed", error=detail["error"])
            return result
        outputs.append(report)
    if variant.pipeline == "map_reduce":
        try:
            prompt, candidates = candidate_input(outputs, rows)
        except ValueError:
            result.update(status="failed", error="reduce_input_limit")
            return result
        detail, report = execute(ledger, key, variant, "reduce", prompt, set(rows), LIMITS,
                                 rows, sessions, candidates)
        result["stages"]["reduce"] = detail
        if report is None:
            result.update(status="failed", error=detail["error"])
            return result
    rejected = sum(len(details.get("rejected", [])) for details in result["stages"].values())
    result.update(status="ok_with_rejections" if rejected else "ok", rejected_count=rejected, report=report)
    return result


def markdown_text(value):
    safe = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"([\\`*_\[\]~])", r"\\\1", " ".join(safe.split()))


def view_report(run_dir, report, results, ledger):
    titles = {"i2": "Тема месяца", "i3": "Запоминающиеся разговоры"}
    lines = ["# Сравнение DeepSeek", "",
             f'Срез: {report["slice"]["start"]} — {report["slice"]["end_exclusive"]} (конец исключён).',
             "Стоимость по зафиксированному usage приведена в USD для двух тарифов.",
             "JSON каждого варианта хранит детали. ID раскрываются локально в source_map.json.", ""]
    for name, result in results.items():
        records = [row for row in ledger.records if row["variant"] == name]
        charged = [row for row in records if "estimated_peak_usd" in row]
        low = sum(row["estimated_off_peak_usd"] for row in charged)
        high = sum(row["estimated_peak_usd"] for row in charged)
        uncached_low = sum(row["without_cache_off_peak_usd"] for row in charged)
        uncached_high = sum(row["without_cache_peak_usd"] for row in charged)
        missing = len(records) - len(charged)
        lines.extend([f"## {name}", "", f"Статус — {result['status']}. "
                      f"Оценка {low:.5f}–{high:.5f} USD, без скидки за кэш {uncached_low:.5f}–{uncached_high:.5f} USD. "
                      f"Запросов без usage — {missing}. Отклонено кандидатов — {result.get('rejected_count', 0)}.", ""])
        if "report" not in result:
            lines.extend([f"Ошибка: {result.get('error', '')}", ""])
            continue
        for kind, title in titles.items():
            lines.extend([f"### {title}", ""])
            for item in result["report"][kind]:
                ids = ", ".join(map(str, item["evidence"]))
                lines.append(f"- **{markdown_text(item['title'])}**. {markdown_text(item['summary'])} (ID {ids})")
            if not result["report"][kind]:
                lines.append("Пусто.")
            lines.append("")
    temporary = run_dir / "comparison.md.tmp"
    temporary.write_text("\n".join(lines), encoding="utf-8")
    temporary.replace(run_dir / "comparison.md")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run"))
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--chat-id")
    parser.add_argument("--month", default="2026-11")
    parser.add_argument("--variant", action="append", choices=[variant.name for variant in VARIANTS])
    parser.add_argument("--budget-usd", default="2.00")
    parser.add_argument("--aliases", type=Path, help="Local JSON object mapping extra names/terms to aliases")
    args = parser.parse_args()
    budget = Decimal(args.budget_usd)
    if not budget.is_finite() or budget <= 0:
        parser.error("--budget-usd must be positive")
    aliases = None
    if args.aliases:
        aliases = json.loads(args.aliases.read_text(encoding="utf-8"))
        if not isinstance(aliases, dict) or any(
            not key.strip() or not isinstance(value, str) or not value.strip() for key, value in aliases.items()
        ):
            parser.error("--aliases must map nonempty strings to nonempty strings")
    variants = [variant for variant in VARIANTS if not args.variant or variant.name in args.variant]
    data = read_slice(args.export, args.month, args.chat_id, aliases)
    rows, sessions, jobs = prepare(data, variants)
    report = plan_report(data, sessions, jobs)
    os.umask(0o077)
    RESULTS.mkdir(exist_ok=True, mode=0o700)
    if args.command == "plan":
        path = RESULTS / "preflight.json"
        write_json(path, report)
        print(path.relative_to(ROOT))
        print(f"Messages: {len(rows)}, ASR: {data.manifest['completed_asr_sent']}, sessions: {len(set(sessions.values()))}")
        for item in report["variants"]:
            print(f"{item['name']}: {item['requests']} request(s), estimate "
                  f"{item['off_peak_usd']:.4f}–{item['peak_usd']:.4f} USD, reserve {item['reserve_peak_usd']:.4f} USD")
        return 0
    key = api_key(ROOT / ".env")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = Path(tempfile.mkdtemp(prefix=stamp + "-", dir=RESULTS))
    write_json(run_dir / "plan.json", report)
    write_json(run_dir / "source_map.json", data.originals)
    ledger = Ledger(run_dir / "requests.json", budget)
    ledger.save()
    results = {}
    print(run_dir.relative_to(ROOT), flush=True)
    for variant, requests, _ in jobs:
        path = run_dir / f"{variant.name}.json"
        print(f"{variant.name}: starting", flush=True)
        result = run_variant(ledger, key, variant, requests, rows, sessions, path)
        results[variant.name] = result
        write_json(path, result)
        view_report(run_dir, report, results, ledger)
        print(f"{variant.name}: {result.get('error', result['status'])}", flush=True)
        if result.get("error") in {"http_401", "http_402", "http_403"}:
            break
    return int(len(results) != len(jobs) or any("report" not in item for item in results.values()))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, InvalidOperation, OSError) as exc:
        # Never echo exception payloads, local message text, URLs, or secrets.
        if isinstance(exc, ValueError) and str(exc).startswith("Fill DEEPSEEK_API_KEY"):
            print(str(exc), file=sys.stderr)
        else:
            print(f"Pilot stopped during local preparation or persistence ({type(exc).__name__}).", file=sys.stderr)
        sys.exit(2)
