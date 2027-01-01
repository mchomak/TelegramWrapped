"""One-pass quantitative metrics for catalog groups a, b and c.

Functions consume only normalized :class:`AnalysisContext` data.  Unknown
timestamps and incomplete metadata stay visible in result status/coverage;
they are never silently turned into zero-duration events.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
import re
import unicodedata
from zoneinfo import ZoneInfo

from .context import AnalysisContext
from .models import MetricResult, MetricStatus, Message


METHOD_VERSION = "quantitative-1.0"
_WORD_RE = re.compile(r"(?<![\w@])[^\W\d_]+(?:[-'’][^\W\d_]+)*(?![\w@])", re.UNICODE)
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_HANDLE_RE = re.compile(r"(?<!\w)@[\w_]{2,}", re.UNICODE)
_SUPPORTED_SPEECH_TYPES = frozenset({"voice_message", "audio", "video_message", "video"})


def _words(text: str) -> tuple[str, ...]:
    """Count alphabetic Unicode tokens, excluding URLs, handles and numbers."""
    text = unicodedata.normalize("NFC", text)
    text = _URL_RE.sub(" ", text)
    text = _HANDLE_RE.sub(" ", text)
    return tuple(match.group(0) for match in _WORD_RE.finditer(text))


def _actor_key(message: Message) -> str:
    return message.actor_id if message.actor_id is not None else "unknown"


def _as_local(message: Message, zone: ZoneInfo) -> datetime | None:
    return message.timestamp.astimezone(zone) if message.timestamp is not None else None


def _declared_dates(context: AnalysisContext) -> tuple[set[date], bool]:
    """Return union of fully declared coverage days, or observed dates.

    The declared day is included only when its whole local calendar day lies
    inside a complete coverage window and the analysis period. If any observed
    chat lacks a complete window, the result falls back to dates with messages
    and reports that denominator as an observed estimate.
    """
    config = context.config
    zone = ZoneInfo(config.timezone)
    chat_ids = set(context.coverage.observed_chat_ids)
    windows = []
    for account_id, chat_id in chat_ids:
        window = config.chat_coverage.get((account_id, chat_id))
        if window is None:
            window = config.chat_coverage.get(chat_id)
        windows.append(window)
    if not chat_ids:
        windows = list(config.chat_coverage.values())
    if not chat_ids or any(window is None or not window.complete or window.start is None or window.end is None for window in windows):
        return set(context.covered_dates), False

    period_start = config.period_start.astimezone(zone)
    period_end = config.period_end.astimezone(zone)
    days: set[date] = set()
    for window in windows:
        assert window is not None and window.start is not None and window.end is not None
        start = max(window.start.astimezone(zone), period_start)
        end = min(window.end.astimezone(zone), period_end)
        if start >= end:
            continue
        current = start.date()
        last = (end - timedelta(microseconds=1)).date()
        while current <= last:
            day_start = datetime.combine(current, time.min, tzinfo=zone)
            day_end = day_start + timedelta(days=1)
            if start <= day_start and end >= day_end:
                days.add(current)
            current += timedelta(days=1)
    return days, True


def _base_status(context: AnalysisContext, *, partial: bool = False) -> MetricStatus:
    if not context.messages and not context.coverage.declared_coverage_chat_ids:
        return MetricStatus.UNAVAILABLE
    if partial or context.coverage.undated_messages or context.coverage.conflicted_keys or not context.coverage.period_coverage_complete:
        return MetricStatus.PARTIAL
    return MetricStatus.COMPUTED


def _make(
    context: AnalysisContext,
    metric_id: str,
    value,
    units: str,
    *,
    partial: bool = False,
    numerator=None,
    denominator=None,
    evidence=(),
    details=None,
    warnings=(),
) -> MetricResult:
    status = _base_status(context, partial=partial)
    result_warnings = tuple(warnings)
    if not context.coverage.period_coverage_complete and context.coverage.period_coverage_warning:
        result_warnings += (context.coverage.period_coverage_warning,)
    return MetricResult(
        metric_id=metric_id,
        value=value,
        units=units,
        status=status,
        method_version=METHOD_VERSION,
        scope={"mode": context.config.mode, "period_start": context.config.period_start.isoformat(), "period_end": context.config.period_end.isoformat(), "timezone": context.config.timezone},
        numerator=numerator,
        denominator=denominator,
        evidence=tuple(evidence),
        coverage=context.coverage.dated_fraction,
        warnings=result_warnings,
        details=details or {},
    )


def _metric_text(message: Message, mode: str) -> str:
    return message.lexical_text(mode)


def _text_words(messages: tuple[Message, ...], mode: str) -> int:
    return sum(len(_words(_metric_text(message, mode))) for message in messages)


def _event_count_by_actor(messages: tuple[Message, ...]) -> dict[str, int]:
    counts = Counter(_actor_key(message) for message in messages)
    return dict(sorted(counts.items()))


def _dated(context: AnalysisContext) -> tuple[Message, ...]:
    return context.dated_messages


def _by_local_date(context: AnalysisContext, messages: tuple[Message, ...]) -> dict[date, list[Message]]:
    zone = ZoneInfo(context.config.timezone)
    grouped: dict[date, list[Message]] = defaultdict(list)
    for message in messages:
        local = _as_local(message, zone)
        if local is not None:
            grouped[local.date()].append(message)
    return grouped


def _top_counts(counts: dict, *, tie_sort=None) -> list:
    if not counts:
        return []
    maximum = max(counts.values())
    winners = [key for key, count in counts.items() if count == maximum]
    return sorted(winners, key=tie_sort or str)


def _date_counts(context: AnalysisContext, messages: tuple[Message, ...]) -> dict[date, int]:
    grouped = _by_local_date(context, messages)
    return {day: len(items) for day, items in grouped.items()}


def _rolling_peak(messages: tuple[Message, ...], zone: ZoneInfo, seconds: int) -> tuple[int, tuple[Message, ...], tuple[datetime, ...]]:
    ordered = sorted((message for message in messages if message.timestamp is not None), key=lambda item: (item.timestamp.astimezone(timezone.utc), item.key.account_id or '', item.key.chat_id, str(item.key.message_id)))
    instants = [message.timestamp.astimezone(timezone.utc) for message in ordered]
    duration = timedelta(seconds=seconds)
    left = 0
    best = 0
    winner_ranges: list[tuple[int, int]] = []
    for right, instant in enumerate(instants):
        while instants[left] + duration <= instant:
            left += 1
        count = right - left + 1
        if count > best:
            best, winner_ranges = count, [(left, right)]
        elif count == best:
            winner_ranges.append((left, right))
    # Keep each tied window as an index pair. Materializing a tuple for each
    # sliding position is quadratic for a long, dense run with a stable peak.
    if not winner_ranges:
        return 0, (), ()
    diff = [0] * (len(ordered) + 1)
    for start, end in winner_ranges:
        diff[start] += 1
        diff[end + 1] -= 1
    evidence: list[Message] = []
    active = 0
    for index, message in enumerate(ordered):
        active += diff[index]
        if active:
            evidence.append(message)
    starts = tuple(instant.astimezone(zone) for instant in dict.fromkeys(instants[start] for start, _ in winner_ranges))
    return best, tuple(evidence), starts


def _duration(message: Message) -> float | None:
    value = message.duration_seconds
    return value if value is not None and value >= 0 else None


def compute_quantitative(context: AnalysisContext) -> dict[str, MetricResult]:
    """Compute catalog metrics a1–a10, b1–b14 and c1–c8/c10/c11/c16/c17."""
    messages = tuple(context.messages)
    dated = _dated(context)
    zone = ZoneInfo(context.config.timezone)
    results: dict[str, MetricResult] = {}

    # Shared counts and channel token totals. Each message is visited a bounded
    # number of times; category metrics reuse these grouped intermediates.
    type_counts = Counter(message.message_type or "unknown" for message in messages)
    actor_counts = Counter(_actor_key(message) for message in messages)
    written_chars = sum(len(message.lexical_text("written")) for message in messages)
    written_chars_no_spaces = sum(len("".join(message.lexical_text("written").split())) for message in messages)
    words_by_mode = {mode: _text_words(messages, mode) for mode in ("written", "spoken", "combined")}
    selected_words = words_by_mode[context.config.mode]
    author_words: Counter = Counter()
    author_chars: Counter = Counter()
    author_written_words: Counter = Counter()
    author_spoken_words: Counter = Counter()
    types_by_actor: dict[str, Counter] = defaultdict(Counter)
    for message in messages:
        actor = _actor_key(message)
        types_by_actor[actor][message.message_type or "unknown"] += 1
        written = message.lexical_text("written")
        spoken = message.lexical_text("spoken")
        author_written_words[actor] += len(_words(written))
        author_spoken_words[actor] += len(_words(spoken))
        author_chars[actor] += len(written)
        author_words[actor] += len(_words(message.lexical_text(context.config.mode)))

    results["a1"] = _make(context, "a1", len(messages), "messages", numerator=len(messages), details={"by_actor": dict(sorted(actor_counts.items())), "by_type": dict(sorted(type_counts.items())), "unknown_author_messages": actor_counts.get("unknown", 0), "conflicted_keys_excluded": context.coverage.conflicted_keys})
    total = len(messages)
    results["a2"] = _make(context, "a2", {"by_actor": {actor: (count / total * 100 if total else None) for actor, count in sorted(actor_counts.items())}, "counts": dict(sorted(actor_counts.items())), "unknown": actor_counts.get("unknown", 0)}, "percent", numerator=total, denominator=total, partial=actor_counts.get("unknown", 0) > 0)
    results["a3"] = _make(context, "a3", selected_words, "words", details={"by_mode": words_by_mode, "by_actor": dict(sorted(author_words.items())), "tokenizer": "unicode alphabetic token; excludes URLs, @handles and numeric-only runs"})
    results["a4"] = _make(context, "a4", {"including_spaces": written_chars, "excluding_whitespace": written_chars_no_spaces, "by_actor": dict(sorted(author_chars.items()))}, "unicode_code_points", details={"channel": "written"})
    results["a5"] = _make(context, "a5", {"total_pages": selected_words / 250, "written_pages": words_by_mode["written"] / 250, "spoken_pages": words_by_mode["spoken"] / 250, "by_actor": {actor: words / 250 for actor, words in sorted(author_words.items())}}, "pages", details={"words_per_page": 250, "by_mode": words_by_mode})

    coverage_days, full_coverage = _declared_dates(context)
    observed_dates = set(context.covered_dates)
    day_denominator = len(coverage_days)
    active_days = len(observed_dates)
    dated_by_actor = Counter(_actor_key(message) for message in dated)
    daily_by_actor = {actor: {
        "messages_per_covered_day": dated_by_actor[actor] / day_denominator if day_denominator else None,
        "messages_per_active_day": dated_by_actor[actor] / active_days if active_days else None,
    } for actor in sorted(actor_counts)}
    results["a6"] = _make(context, "a6", {"messages_per_covered_day": len(dated) / day_denominator if day_denominator else None, "messages_per_active_day": len(dated) / active_days if active_days else None, "covered_days": day_denominator, "observed_days": active_days, "by_actor": daily_by_actor}, "messages_per_day", partial=not full_coverage, numerator=len(dated), denominator=day_denominator or None, warnings=() if full_coverage else ("Declared complete day coverage unavailable; covered-day rate uses observed active dates only.",))
    results["a7"] = _make(context, "a7", {"by_type": dict(sorted(type_counts.items())), "unknown_type_count": type_counts.get("unknown", 0), "by_actor": {actor: dict(counts) for actor, counts in sorted(types_by_actor.items())}}, "messages")
    results["a8"] = _make(context, "a8", {"written_words": words_by_mode["written"], "spoken_words": words_by_mode["spoken"], "written_fraction": words_by_mode["written"] / sum(words_by_mode[channel] for channel in ("written", "spoken")) if sum(words_by_mode[channel] for channel in ("written", "spoken")) else None, "spoken_fraction": words_by_mode["spoken"] / sum(words_by_mode[channel] for channel in ("written", "spoken")) if sum(words_by_mode[channel] for channel in ("written", "spoken")) else None, "by_actor": {actor: {"written_words": author_written_words[actor], "spoken_words": author_spoken_words[actor]} for actor in sorted(actor_counts)}}, "fraction", partial=any(message.message_type in _SUPPORTED_SPEECH_TYPES and (message.asr_status != "completed" or not message.spoken_text) for message in messages))
    known_author_words = {actor: count for actor, count in author_words.items() if actor != "unknown"}
    max_words = max(known_author_words.values(), default=None)
    leaders = sorted(actor for actor, count in known_author_words.items() if count == max_words) if max_words is not None else []
    results["a9"] = _make(context, "a9", {"leaders": leaders, "words": max_words, "by_actor": dict(sorted(known_author_words.items())), "unknown_author_words": author_words.get("unknown", 0)}, "words", partial=author_words.get("unknown", 0) > 0, evidence=tuple(message.key for message in messages if message.actor_id is not None and message.actor_id in leaders))
    first_period_date = context.config.period_start.astimezone(zone).date()
    last_period_date = (context.config.period_end.astimezone(timezone.utc) - timedelta(microseconds=1)).astimezone(zone).date()
    period_days = (last_period_date - first_period_date).days + 1
    dates_by_actor = defaultdict(set)
    for message in dated:
        dates_by_actor[_actor_key(message)].add(_as_local(message, zone).date())
    results["a10"] = _make(context, "a10", active_days, "active_days", details={
        "dates": [day.isoformat() for day in sorted(observed_dates)], "period_days": period_days,
        "period_start_date": first_period_date.isoformat(), "period_last_date": last_period_date.isoformat(),
        "active_fraction": active_days / period_days, "period_complete": full_coverage,
        "active_days_by_actor": {actor: len(days) for actor, days in sorted(dates_by_actor.items())},
    })

    dated_by_date = _by_local_date(context, dated)
    count_by_date = {day: len(items) for day, items in dated_by_date.items()}
    hour_counts = Counter(_as_local(message, zone).hour for message in dated)
    weekday_counts = Counter(_as_local(message, zone).weekday() for message in dated)
    month_counts = Counter(_as_local(message, zone).strftime("%Y-%m") for message in dated)
    season_for = lambda month: "winter" if month in (12, 1, 2) else "spring" if month in (3, 4, 5) else "summer" if month in (6, 7, 8) else "autumn"
    season_counts = Counter(season_for(_as_local(message, zone).month) for message in dated)
    night = tuple(message for message in dated if _as_local(message, zone).hour < 6)
    morning = tuple(message for message in dated if 6 <= _as_local(message, zone).hour < 12)
    day_actor_counts: dict[str, Counter] = defaultdict(Counter)
    actor_hours, actor_weekdays, actor_seasons, actor_day_types = (defaultdict(Counter) for _ in range(4))
    for message in dated:
        local = _as_local(message, zone)
        actor = _actor_key(message)
        day_actor_counts[local.date().isoformat()][actor] += 1
        actor_hours[actor][local.hour] += 1
        actor_weekdays[actor][local.weekday()] += 1
        actor_seasons[actor][season_for(local.month)] += 1
        actor_day_types[actor]["weekend" if local.weekday() >= 5 else "weekdays"] += 1
    results["b1"] = _make(context, "b1", {"leaders": _top_counts(dict(hour_counts), tie_sort=int), "by_hour": {hour: hour_counts.get(hour, 0) for hour in range(24)}, "by_actor": {actor: {hour: counts[hour] for hour in range(24)} for actor, counts in actor_hours.items()}}, "messages_by_hour", partial=not dated, numerator=len(dated), denominator=len(messages) or None)
    max_day_count = max(count_by_date.values(), default=None)
    max_days = sorted(day for day, count in count_by_date.items() if count == max_day_count) if max_day_count is not None else []
    results["b2"] = _make(context, "b2", {"dates": [day.isoformat() for day in max_days], "count": max_day_count, "by_date_actor": {day.isoformat(): dict(day_actor_counts[day.isoformat()]) for day in max_days}, "message_ids": {day.isoformat(): [item.key for item in dated_by_date[day]] for day in max_days}}, "messages", evidence=tuple(item.key for day in max_days for item in dated_by_date[day]))
    max_month = max(month_counts.values(), default=None)
    actor_months = _actor_month_counts(dated, zone)
    results["b3"] = _make(context, "b3", {"leaders": _top_counts(dict(month_counts)), "by_month": dict(sorted(month_counts.items())), "max_count": max_month, "by_actor_month": actor_months, "complete_coverage": full_coverage}, "messages", partial=not full_coverage, warnings=() if full_coverage else ("Month completeness is unknown; no partial month is inferred as complete.",))
    weekday_days: Counter = Counter(day.weekday() for day in coverage_days)
    weekday_averages = {weekday: weekday_counts.get(weekday, 0) / weekday_days[weekday] if weekday_days[weekday] else None for weekday in range(7)}
    max_weekday_average = max((value for value in weekday_averages.values() if value is not None), default=None)
    results["b4"] = _make(context, "b4", {"leaders": [weekday for weekday, value in weekday_averages.items() if value == max_weekday_average] if max_weekday_average is not None else [], "counts": {weekday: weekday_counts.get(weekday, 0) for weekday in range(7)}, "covered_days": dict(weekday_days), "average_per_covered_day": weekday_averages, "by_actor": {actor: {day: counts[day] / weekday_days[day] if weekday_days[day] else None for day in range(7)} for actor, counts in actor_weekdays.items()}}, "messages_per_weekday", partial=not full_coverage)
    season_days: Counter = Counter(season_for(day.month) for day in coverage_days)
    results["b5"] = _make(context, "b5", {"leaders": _top_counts(dict(season_counts)), "counts": {season: season_counts.get(season, 0) for season in ("winter", "spring", "summer", "autumn")}, "covered_days": {season: season_days.get(season, 0) for season in ("winter", "spring", "summer", "autumn")}, "by_actor": {actor: {season: counts[season] for season in ("winter", "spring", "summer", "autumn")} for actor, counts in actor_seasons.items()}}, "messages_by_season", partial=not full_coverage)
    night_by_actor = _event_count_by_actor(night)
    night_total = len(night)
    results["b6"] = _make(context, "b6", {"night_count": night_total, "dated_count": len(dated), "fraction": night_total / len(dated) if dated else None, "by_actor": night_by_actor}, "messages", numerator=night_total, denominator=len(dated) or None, partial=not dated)
    results["b7"] = _make(context, "b7", {"by_actor": {actor: {"night_count": count, "share_of_night": count / night_total if night_total else None, "share_of_actor_messages": count / dated_by_actor[actor] if dated_by_actor.get(actor) else None} for actor, count in sorted(night_by_actor.items())}}, "fraction", denominator=night_total or None, partial=not dated)
    latest_clock = max((_as_local(message, zone).time() for message in night), default=None)
    latest_items = tuple(message for message in night if _as_local(message, zone).time() == latest_clock) if latest_clock else ()
    results["b8"] = _make(context, "b8", {"local_time": latest_clock.isoformat() if latest_clock else None, "dates": sorted({_as_local(message, zone).date().isoformat() for message in latest_items}), "authors": sorted({_actor_key(message) for message in latest_items}), "message_ids": [message.key for message in latest_items]}, "local_time", evidence=tuple(message.key for message in latest_items))
    results["b9"] = _make(context, "b9", {"morning_count": len(morning), "dated_count": len(dated), "fraction": len(morning) / len(dated) if dated else None, "by_actor": _event_count_by_actor(morning)}, "messages", numerator=len(morning), denominator=len(dated) or None, partial=not dated)
    weekend_days = sum(1 for day in coverage_days if day.weekday() >= 5)
    weekday_covered_days = sum(1 for day in coverage_days if day.weekday() < 5)
    weekend_count = sum(count for day, count in count_by_date.items() if day.weekday() >= 5)
    workday_count = sum(count for day, count in count_by_date.items() if day.weekday() < 5)
    results["b10"] = _make(context, "b10", {"weekdays": {"count": workday_count, "covered_days": weekday_covered_days, "average": workday_count / weekday_covered_days if weekday_covered_days else None}, "weekend": {"count": weekend_count, "covered_days": weekend_days, "average": weekend_count / weekend_days if weekend_days else None}, "by_actor": {actor: dict(counts) for actor, counts in actor_day_types.items()}}, "messages_per_day_type", partial=not full_coverage)
    starts = sorted(coverage_days) or sorted(observed_dates)
    windows: dict[date, int] = {start: sum(count for day, count in count_by_date.items() if start <= day < start + timedelta(days=7)) for start in starts}
    max_week = max(windows.values(), default=None)
    results["b11"] = _make(context, "b11", {"leaders": [start.isoformat() for start, count in windows.items() if count == max_week] if max_week is not None else [], "by_window": {start.isoformat(): count for start, count in windows.items()}, "count": max_week}, "messages_per_7_days", partial=not full_coverage)
    calendar = {day.isoformat(): count_by_date.get(day, 0) for day in sorted(coverage_days)} if full_coverage else {day.isoformat(): count for day, count in sorted(count_by_date.items())}
    results["b12"] = _make(context, "b12", {"calendar": calendar, "zero_days_included": full_coverage}, "messages_by_date", partial=not full_coverage)
    results["b13"] = _make(context, "b13", {"by_month": dict(sorted(month_counts.items())), "by_actor_month": actor_months, "covered_months": sorted({day.strftime("%Y-%m") for day in coverage_days}), "incomplete_coverage": not full_coverage}, "messages_by_month", partial=not full_coverage)
    peak_count, peak_messages, peak_starts = _rolling_peak(dated, zone, 3600)
    results["b14"] = _make(context, "b14", {"count": peak_count if dated else None, "message_ids": [message.key for message in peak_messages], "window_seconds": 3600, "peak_windows": [{"start_at": start.isoformat(), "end_at": (start.astimezone(timezone.utc) + timedelta(hours=1)).astimezone(zone).isoformat()} for start in peak_starts]}, "messages_per_hour", evidence=tuple(message.key for message in peak_messages))

    voice = tuple(message for message in messages if message.message_type == "voice_message")
    audio_voice = tuple(message for message in messages if message.message_type in {"voice_message", "audio"})
    rounds = tuple(message for message in messages if message.message_type == "video_message")
    known_durations = tuple(message for message in audio_voice if _duration(message) is not None)
    total_audio_seconds = sum(_duration(message) or 0 for message in known_durations)
    duration_by_actor: Counter = Counter()
    for message in known_durations:
        duration_by_actor[_actor_key(message)] += _duration(message) or 0
    results["c1"] = _make(context, "c1", {"hours": total_audio_seconds / 3600, "seconds": total_audio_seconds, "known_duration_messages": len(known_durations), "duration_unknown_messages": len(audio_voice) - len(known_durations), "round_video_seconds": sum(_duration(message) or 0 for message in rounds if _duration(message) is not None)}, "hours", partial=len(known_durations) != len(audio_voice), numerator=total_audio_seconds, denominator=len(known_durations), details={"by_actor_seconds": dict(sorted(duration_by_actor.items()))})
    results["c2"] = _make(context, "c2", {"by_actor_seconds": dict(sorted(duration_by_actor.items())), "leaders": _top_counts(dict(duration_by_actor)), "speaker_identity": "message sender; actual recorded speaker is not known"}, "seconds", partial=len(known_durations) != len(audio_voice))
    voice_duration = tuple(message for message in voice if _duration(message) is not None)
    results["c3"] = _make(context, "c3", {"voice_message": len(voice), "audio": sum(1 for message in messages if message.message_type == "audio"), "by_actor": {actor: {"voice_message": counts["voice_message"], "audio": counts["audio"]} for actor, counts in sorted(types_by_actor.items())}}, "messages", evidence=tuple(message.key for message in audio_voice))
    longest_voice = max((_duration(message) for message in voice_duration), default=None)
    longest_messages = tuple(message for message in voice_duration if _duration(message) == longest_voice) if longest_voice is not None else ()
    results["c4"] = _make(context, "c4", {"duration_seconds": longest_voice, "messages": [{"key": message.key, "actor_id": message.actor_id, "timestamp": message.timestamp.isoformat() if message.timestamp else None, "media_path": message.media_path} for message in longest_messages]}, "seconds", partial=len(voice_duration) != len(voice), evidence=tuple(message.key for message in longest_messages))
    voice_seconds_by_actor: Counter = Counter()
    voice_count_by_actor: Counter = Counter()
    for message in voice_duration:
        voice_seconds_by_actor[_actor_key(message)] += _duration(message) or 0
        voice_count_by_actor[_actor_key(message)] += 1
    total_voice_seconds = sum(_duration(message) or 0 for message in voice_duration)
    results["c5"] = _make(context, "c5", {"mean_seconds": total_voice_seconds / len(voice_duration) if voice_duration else None, "known_duration_count": len(voice_duration), "by_actor": {actor: {"seconds": voice_seconds_by_actor[actor], "known_duration_count": voice_count_by_actor[actor], "mean_seconds": voice_seconds_by_actor[actor] / voice_count_by_actor[actor]} for actor in sorted(voice_count_by_actor)}}, "seconds", partial=len(voice_duration) != len(voice), numerator=total_voice_seconds, denominator=len(voice_duration) or None)

    speech_media = tuple(message for message in messages if message.message_type in _SUPPORTED_SPEECH_TYPES)
    completed = tuple(message for message in speech_media if message.asr_status == "completed" and message.spoken_text and message.forward_kind.value in {"none", "own"})
    spoken_words_by_actor = Counter()
    spoken_words_by_type = Counter()
    completed_durations: list[Message] = []
    for message in completed:
        count = len(_words(message.lexical_text("spoken")))
        spoken_words_by_actor[_actor_key(message)] += count
        spoken_words_by_type[message.message_type] += count
        if _duration(message) is not None:
            completed_durations.append(message)
    known_asr_duration = sum(_duration(message) or 0 for message in completed_durations)
    missing_asr = len(speech_media) - len(completed)
    results["c6"] = _make(context, "c6", {"spoken_words": sum(spoken_words_by_actor.values()), "by_actor": dict(sorted(spoken_words_by_actor.items())), "by_type": dict(sorted(spoken_words_by_type.items())), "media_files": len(speech_media), "completed_nonempty_asr_files": len(completed), "asr_coverage_fraction": len(completed) / len(speech_media) if speech_media else None, "known_duration_seconds": known_asr_duration, "duration_coverage_files": len(completed_durations)}, "words", partial=missing_asr > 0, numerator=len(completed), denominator=len(speech_media) or None, warnings=((f"{missing_asr} speech media item(s) have no completed non-empty ASR.",) if missing_asr else ()))
    spoken_speed = 60 * sum(len(_words(message.lexical_text("spoken"))) for message in completed_durations) / known_asr_duration if known_asr_duration > 0 else None
    results["c7"] = _make(context, "c7", {"words_per_minute": spoken_speed, "spoken_words_with_known_duration": sum(len(_words(message.lexical_text("spoken"))) for message in completed_durations), "duration_seconds": known_asr_duration, "eligible_files": len(completed_durations), "by_actor_words_per_minute": _actor_speech_speed(completed_durations)}, "words_per_minute", partial=missing_asr > 0 or len(completed_durations) != len(completed), numerator=sum(len(_words(message.lexical_text("spoken"))) for message in completed_durations), denominator=known_asr_duration or None)
    by_day_voice_seconds: Counter = Counter()
    voice_media_dated = tuple(message for message in audio_voice if message.timestamp is not None)
    for message in voice_media_dated:
        local = _as_local(message, zone)
        if _duration(message) is not None:
            by_day_voice_seconds[local.date().isoformat()] += _duration(message) or 0
    max_talk = max(by_day_voice_seconds.values(), default=None)
    results["c8"] = _make(context, "c8", {"date": _top_counts(dict(by_day_voice_seconds))[0] if max_talk is not None else None, "dates": _top_counts(dict(by_day_voice_seconds)), "duration_seconds": max_talk}, "seconds", partial=len(voice_media_dated) != len(audio_voice))
    results["c10"] = _make(context, "c10", {"count": len(rounds), "by_actor": dict(sorted(Counter(_actor_key(message) for message in rounds).items()))}, "video_messages", evidence=tuple(message.key for message in rounds))
    round_known = tuple(message for message in rounds if _duration(message) is not None)
    round_seconds_by_actor = Counter()
    for message in round_known:
        round_seconds_by_actor[_actor_key(message)] += _duration(message)
    results["c11"] = _make(context, "c11", {"duration_seconds": sum(_duration(message) or 0 for message in round_known), "known_duration_count": len(round_known), "unknown_duration_count": len(rounds) - len(round_known), "by_actor_seconds": dict(round_seconds_by_actor)}, "seconds", partial=len(round_known) != len(rounds), numerator=sum(_duration(message) or 0 for message in round_known), denominator=len(round_known) or None)
    results["c16"] = _make(context, "c16", {"by_actor": {actor: {"voice_message": sum(message.message_type == "voice_message" for message in items), "audio": sum(message.message_type == "audio" for message in items), "video_message": sum(message.message_type == "video_message" for message in items), "message_count": len(items), "voice_fraction": sum(message.message_type == "voice_message" for message in items) / len(items) if items else None, "audio_fraction": sum(message.message_type == "audio" for message in items) / len(items) if items else None, "video_message_fraction": sum(message.message_type == "video_message" for message in items) / len(items) if items else None} for actor, items in sorted(context.by_actor.items(), key=lambda item: str(item[0]))}}, "fraction")
    results["c17"] = _voice_runs(context)
    return results


def _actor_month_counts(messages: tuple[Message, ...], zone: ZoneInfo) -> dict[str, dict[str, int]]:
    grouped: dict[str, Counter] = defaultdict(Counter)
    for message in messages:
        local = message.timestamp.astimezone(zone)
        grouped[_actor_key(message)][local.strftime("%Y-%m")] += 1
    return {actor: dict(sorted(counts.items())) for actor, counts in sorted(grouped.items())}


def _actor_speech_speed(messages: list[Message]) -> dict[str, float | None]:
    words: Counter = Counter()
    seconds: Counter = Counter()
    for message in messages:
        actor = _actor_key(message)
        words[actor] += len(_words(message.lexical_text("spoken")))
        seconds[actor] += _duration(message) or 0
    return {actor: (60 * words[actor] / seconds[actor] if seconds[actor] > 0 else None) for actor in sorted(seconds)}


def _voice_runs(context: AnalysisContext) -> MetricResult:
    by_chat: dict[tuple[str | None, str], list[Message]] = defaultdict(list)
    for message in context.dated_messages:
        by_chat[(message.key.account_id, message.key.chat_id)].append(message)
    undated_chats = {(message.key.account_id, message.key.chat_id) for message in context.messages if message.timestamp is None}
    max_run = 0
    winners: list[tuple[Message, ...]] = []
    for sequence in by_chat.values():
        chat_key = (sequence[0].key.account_id, sequence[0].key.chat_id)
        if chat_key in undated_chats:
            # Its chronological position is unknowable, so no multi-message
            # consecutive run can be asserted for this chat.
            for message in sequence:
                if message.message_type == "voice_message":
                    if max_run < 1:
                        max_run, winners = 1, [(message,)]
                    elif max_run == 1:
                        winners.append((message,))
            continue
        run: list[Message] = []
        previous: Message | None = None
        for message in sequence:
            adjacent = previous is not None and message.timestamp is not None and previous.timestamp is not None and (message.timestamp - previous.timestamp).total_seconds() < context.config.gap_seconds
            same_speaker_voice = message.message_type == "voice_message" and adjacent and previous is not None and previous.message_type == "voice_message" and previous.actor_id == message.actor_id
            if not same_speaker_voice:
                if len(run) > max_run:
                    max_run, winners = len(run), [tuple(run)]
                elif len(run) == max_run and run:
                    winners.append(tuple(run))
                run = [message] if message.message_type == "voice_message" else []
            else:
                run.append(message)
            previous = message
        if len(run) > max_run:
            max_run, winners = len(run), [tuple(run)]
        elif len(run) == max_run and run:
            winners.append(tuple(run))
    unique = {tuple(message.key for message in run): run for run in winners}
    runs = list(unique.values())
    return _make(context, "c17", {"max_run": max_run if context.messages else None, "runs": [[message.key for message in run] for run in runs], "actors": sorted({run[0].actor_id for run in runs if run and run[0].actor_id is not None}), "gap_seconds": context.config.gap_seconds}, "consecutive_voice_messages", evidence=tuple(message.key for run in runs for message in run), partial=context.coverage.undated_messages > 0)
