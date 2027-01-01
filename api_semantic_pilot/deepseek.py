"""DeepSeek-only transport and usage accounting. No request text in logs."""

import json
import re
import time
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from experiments import OUTPUT_LIMIT, SYSTEM

ENDPOINT = "https://api.deepseek.com/chat/completions"
PRICING_SOURCE = "https://api-docs.deepseek.com/quick_start/pricing/"
PRICE_DATE = "2026-12-31"
# USD per million: uncached input, cached input, output. Peak is twice off-peak.
OFF_PEAK = {
    "deepseek-flash": ("0.15", "0.003", "0.60"),
    "deepseek-v4-pro": ("0.66", "0.022", "1.98"),
}


def cost(model, input_miss, input_hit, output):
    units = (input_miss, input_hit, output)
    return sum(Decimal(rate) * count for rate, count in zip(OFF_PEAK[model], units)) / 1_000_000


def usage_counts(usage):
    if not isinstance(usage, dict):
        return None
    total, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
    cache_detail = usage.get("prompt_tokens_details")
    cached = usage.get("prompt_cache_hit_tokens",
                       cache_detail.get("cached_tokens", 0) if isinstance(cache_detail, dict) else 0)
    if any(type(n) is not int or n < 0 for n in (total, completion, cached)) or cached > total:
        return None
    return total - cached, cached, completion


def estimate(variant, user_bytes):
    size = len(SYSTEM.encode("utf-8")) + user_bytes
    heuristic = (size + 2) // 3 + 256
    reserve = size + 512
    if reserve + OUTPUT_LIMIT > 1_000_000:
        raise ValueError("Request exceeds the pilot context guard")
    likely = cost(variant.model, heuristic, 0, OUTPUT_LIMIT)
    worst = cost(variant.model, reserve, 0, OUTPUT_LIMIT) * 2
    return {"input_tokens_heuristic": heuristic, "input_tokens_reserved": reserve,
            "off_peak_usd": likely, "peak_usd": likely * 2, "reserve_peak_usd": worst}


def api_key(path):
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r'\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=\s*(.*?)\s*', line)
            if match:
                value = match[1].strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                    value = value[1:-1]
                if value and not any(ch.isspace() for ch in value):
                    return value
    raise ValueError("Fill DEEPSEEK_API_KEY in the root .env")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call(variant, prompt, key, *, system=SYSTEM, max_tokens=OUTPUT_LIMIT):
    body = {
        "model": variant.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "thinking": {"type": "enabled" if variant.thinking else "disabled"},
        "response_format": {"type": "json_object"},
        "max_tokens": max_tokens,
        "stream": False,
    }
    if variant.thinking:
        body["reasoning_effort"] = "low"
    if variant.temperature is not None:
        body["temperature"] = variant.temperature
    request = Request(ENDPOINT, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    started = time.monotonic()
    try:
        with opener.open(request, timeout=300) as response:
            result = json.load(response)
    except HTTPError as exc:
        exc.close()
        result = {"error": f"http_{exc.code}"}
    except (URLError, OSError, ValueError):
        result = {"error": "transport_or_invalid_response"}
    return result, round(time.monotonic() - started, 2)
