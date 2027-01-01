"""Conversation habits metrics d1–d19 over normalized messages."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

from .context import AnalysisContext
from .models import Message, MessageKey, MetricResult, MetricStatus
from .responses import analyze_responses, build_sessions_and_turns


METHOD_VERSION = "habits-1.0"
_SECOND = {"second", "seconds", "second_precision", "unix_second", "1s", "s"}


def _second_precision(value: str) -> bool:
    return value.casefold().replace("-", "_") in _SECOND


def _status(context: AnalysisContext, partial: bool = False) -> MetricStatus:
    if not context.messages and not context.coverage.declared_coverage_chat_ids:
        return MetricStatus.UNAVAILABLE
    return MetricStatus.PARTIAL if partial or context.coverage.conflicted_keys or context.coverage.undated_messages or not context.coverage.period_coverage_complete else MetricStatus.COMPUTED


def _result(context, metric_id, value, units, *, partial=False, evidence=(), numerator=None, denominator=None, warnings=(), details=None, method_version=METHOD_VERSION):
    result_warnings = tuple(warnings)
    if context.coverage.period_coverage_warning:
        result_warnings += (context.coverage.period_coverage_warning,)
    return MetricResult(metric_id, value, units, _status(context, partial), method_version,
                        scope={"period_start": context.config.period_start.isoformat(), "period_end": context.config.period_end.isoformat(), "timezone": context.config.timezone},
                        numerator=numerator, denominator=denominator, evidence=tuple(evidence),
                        coverage=context.coverage.dated_fraction, warnings=result_warnings, details=details or {})


def _key_order(key: MessageKey):
    return (key.account_id or "", key.chat_id, str(key.message_id))


def _by_key(context: AnalysisContext) -> dict[MessageKey, Message]:
    return {message.key: message for message in context.messages}


def _actor(message: Message) -> str:
    return message.actor_id if message.actor_id is not None else "unknown"


def _turn_details(context: AnalysisContext):
    return build_sessions_and_turns(context.messages, context.config)


def _session_visible(session, message_by_key: dict[MessageKey, Message]) -> bool:
    return any(key in message_by_key for key in session.message_keys)


def _active_streak(context: AnalysisContext):
    zone = ZoneInfo(context.config.timezone)
    by_chat: dict[tuple[str | None, str], set] = defaultdict(set)
    for message in context.dated_messages:
        by_chat[(message.key.account_id, message.key.chat_id)].add(message.timestamp.astimezone(zone).date())
    result = {}
    for (account, chat), days in by_chat.items():
        ordered = sorted(days)
        best = run = 1
        best_ranges = []
        start = previous = ordered[0]
        for day in ordered[1:]:
            if day == previous + timedelta(days=1):
                run += 1
            else:
                if run > best:
                    best, best_ranges = run, [(start, previous)]
                elif run == best:
                    best_ranges.append((start, previous))
                start, run = day, 1
            previous = day
        if run > best:
            best, best_ranges = run, [(start, previous)]
        elif run == best:
            best_ranges.append((start, previous))
        result[(account, chat)] = {"longest_streak_days": best, "ranges": best_ranges, "active_days": len(days)}
    return result


def compute_habits(context: AnalysisContext) -> dict[str, MetricResult]:
    """Compute d1–d19; uncertain coverage and metadata are surfaced in status."""
    messages = tuple(context.messages)
    dated = tuple(context.dated_messages)
    by_key = _by_key(context)
    structure = _turn_details(context)
    response = analyze_responses(messages, context.config)
    results: dict[str, MetricResult] = {}

    # Starts and ends only use sessions with a known boundary in coverage.
    start_counts, end_counts = Counter(), Counter()
    starts, ends = [], []
    incomplete_left = incomplete_right = 0
    for session in structure.sessions:
        keys = [key for key in session.message_keys if key in by_key]
        if not keys:
            continue
        first = by_key[keys[0]]
        last = by_key[keys[-1]]
        if session.incomplete_left:
            incomplete_left += 1
        elif first.actor_id is not None:
            start_counts[first.actor_id] += 1
            starts.append(first.key)
        if session.incomplete_right:
            incomplete_right += 1
        elif last.actor_id is not None:
            end_counts[last.actor_id] += 1
            ends.append(last.key)
    results["d1"] = _result(context, "d1", {"by_actor": dict(sorted(start_counts.items())), "eligible_sessions": sum(start_counts.values()), "incomplete_left_sessions": incomplete_left}, "sessions", partial=incomplete_left > 0, evidence=starts)
    results["d2"] = _result(context, "d2", {"by_actor": dict(sorted(end_counts.items())), "eligible_sessions": sum(end_counts.values()), "incomplete_right_sessions": incomplete_right}, "sessions", partial=incomplete_right > 0, evidence=ends)

    # d3–d5 use the RESP selected set, never independent upstream latency.
    observations = response.selected
    delays = sorted(item.elapsed_seconds for item in observations)
    median = (delays[(len(delays) - 1) // 2] + delays[len(delays) // 2]) / 2 if delays else None
    by_kind = {}
    for kind in ("implicit", "explicit", "reaction"):
        items = tuple(response.selected_by_kind.get(kind, ()))
        values = sorted(item.elapsed_seconds for item in items)
        by_kind[kind] = {"observations": len(items), "median_seconds": (values[(len(values)-1)//2] + values[len(values)//2]) / 2 if values else None, "values_seconds": values}
    by_actor = {}
    for actor in sorted({item.responding_actor_id for item in observations}):
        actor_values = sorted(item.elapsed_seconds for item in observations if item.responding_actor_id == actor)
        actor_kinds = {}
        for kind in ("implicit", "explicit", "reaction"):
            values = sorted(item.elapsed_seconds for item in response.selected_by_kind.get(kind, ()) if item.responding_actor_id == actor)
            actor_kinds[kind] = {"observations": len(values), "median_seconds": (values[(len(values)-1)//2] + values[len(values)//2]) / 2 if values else None, "values_seconds": values}
        by_actor[actor] = {"observations": len(actor_values), "median_seconds": (actor_values[(len(actor_values)-1)//2] + actor_values[len(actor_values)//2]) / 2, "by_kind": actor_kinds}
    results["d3"] = _result(context, "d3", {"median_seconds": median, "observations": len(delays), "by_kind": by_kind, "by_actor": by_actor}, "seconds", partial=not context.config.chat_coverage or bool(response.warnings), evidence=tuple(item.target_key for item in observations), denominator=len(delays) or None, method_version="habits-1.1")
    fast_by_actor = Counter(item.responding_actor_id for item in observations if item.elapsed_seconds < 60)
    fast = sum(fast_by_actor.values())
    fast_breakdown = {
        actor: {"fast_count": fast_by_actor[actor], "eligible_count": row["observations"]}
        for actor, row in by_actor.items()
    }
    results["d4"] = _result(context, "d4", {"fast_count": fast, "eligible_count": len(delays), "fraction": fast / len(delays) if delays else None, "threshold_seconds": 60, "by_actor": fast_breakdown}, "fraction", partial=not context.config.chat_coverage or bool(response.warnings), numerator=fast, denominator=len(delays) or None, evidence=tuple(item.target_key for item in observations))
    maximum = max(delays) if delays else None
    longest = [item for item in observations if item.elapsed_seconds == maximum] if maximum is not None else []
    results["d5"] = _result(context, "d5", {"max_seconds": maximum, "winners": [{"source_turn_id": item.source_turn_id, "responding_actor_id": item.responding_actor_id, "kind": item.kind, "target_key": item.target_key, "event_id": item.event_id, "elapsed_seconds": item.elapsed_seconds} for item in longest], "late_exclusions": [item for item in response.exclusions if item.reason.startswith("late_")]}, "seconds", partial=not context.config.chat_coverage or bool(response.warnings), evidence=tuple(item.target_key for item in longest))

    # Session and turn counts, max ties retained.
    lengths = [(len(turn.message_keys), turn) for turn in structure.turns]
    max_turn = max((count for count, _ in lengths), default=None)
    turn_winners = [turn for count, turn in lengths if count == max_turn] if max_turn is not None else []
    results["d6"] = _result(context, "d6", {"maximum_messages": max_turn, "leaders": [{"actor_id": turn.actor_id, "count": len(turn.message_keys), "keys": turn.message_keys} for turn in turn_winners]}, "messages", partial=bool(context.coverage.undated_messages), evidence=tuple(key for turn in turn_winners for key in turn.message_keys))
    turns_by_actor: dict[str, list] = defaultdict(list)
    for turn in structure.turns:
        turns_by_actor[turn.actor_id].append(turn)
    d7 = {actor: {"multi_message_turns": sum(len(turn.message_keys) >= 2 for turn in turns), "turn_count": len(turns), "fraction": sum(len(turn.message_keys) >= 2 for turn in turns) / len(turns) if turns else None, "length_distribution": dict(sorted(Counter(len(turn.message_keys) for turn in turns).items()))} for actor, turns in sorted(turns_by_actor.items())}
    results["d7"] = _result(context, "d7", {"by_actor": d7}, "fraction", partial=bool(context.coverage.undated_messages), evidence=tuple(key for turn in structure.turns for key in turn.message_keys))
    visible_sessions = [session for session in structure.sessions if _session_visible(session, by_key)]
    results["d8"] = _result(context, "d8", {"session_count": len(visible_sessions), "incomplete_boundary_sessions": sum(session.incomplete_left or session.incomplete_right for session in visible_sessions), "sessions": [{"session_id": session.session_id, "message_keys": session.message_keys, "incomplete_left": session.incomplete_left, "incomplete_right": session.incomplete_right} for session in visible_sessions]}, "sessions", partial=any(session.incomplete_left or session.incomplete_right for session in visible_sessions), evidence=tuple(key for session in visible_sessions for key in session.message_keys))

    durations = [(session.end_at - session.start_at).total_seconds() for session in visible_sessions]
    longest_duration = max(durations) if durations else None
    longest_sessions = [session for session, duration in zip(visible_sessions, durations) if duration == longest_duration] if longest_duration is not None else []
    results["d9"] = _result(context, "d9", {"duration_seconds": longest_duration, "winners": [{"session_id": session.session_id, "start_at": session.start_at, "end_at": session.end_at, "message_count": len(session.message_keys), "message_keys": session.message_keys} for session in longest_sessions]}, "seconds", partial=any(session.incomplete_left or session.incomplete_right for session in visible_sessions), evidence=tuple(key for session in longest_sessions for key in session.message_keys))
    counts = [len(session.message_keys) for session in visible_sessions]
    busiest = max(counts) if counts else None
    busiest_sessions = [session for session, count in zip(visible_sessions, counts) if count == busiest] if busiest is not None else []
    zone = ZoneInfo(context.config.timezone)
    results["d10"] = _result(context, "d10", {"message_count": busiest, "winners": [{"session_id": session.session_id, "start_at": session.start_at.astimezone(zone).isoformat(), "end_at": session.end_at.astimezone(zone).isoformat(), "duration_seconds": (session.end_at-session.start_at).total_seconds(), "actors": sorted({by_key[key].actor_id for key in session.message_keys if key in by_key and by_key[key].actor_id}), "message_keys": session.message_keys} for session in busiest_sessions]}, "messages", partial=any(session.incomplete_left or session.incomplete_right for session in visible_sessions), evidence=tuple(key for session in busiest_sessions for key in session.message_keys))

    streaks = _active_streak(context)
    streak_result = {f"{account or ''}:{chat}": data for (account, chat), data in sorted(streaks.items(), key=lambda item: repr(item[0]))}
    results["d11"] = _result(context, "d11", {"by_chat": streak_result, "longest_streak_days": max((item["longest_streak_days"] for item in streaks.values()), default=None)}, "days", partial=not context.config.chat_coverage, evidence=tuple(message.key for message in dated))

    ordered_by_chat: dict[tuple[str | None, str], list[Message]] = defaultdict(list)
    for message in dated:
        ordered_by_chat[(message.key.account_id, message.key.chat_id)].append(message)
    gaps = []
    pauses = []
    for chat, items in ordered_by_chat.items():
        items.sort(key=lambda item: (item.timestamp, _key_order(item.key)))
        for previous, current in zip(items, items[1:]):
            seconds = (current.timestamp - previous.timestamp).total_seconds()
            if seconds < 0:
                continue
            entry = {"from_key": previous.key, "to_key": current.key, "seconds": seconds, "chat": chat}
            if seconds >= context.config.long_gap_seconds:
                pauses.append(entry)
            # Every adjacent pair inside the observed interval is an internal
            # silence, even when it exceeds the long-gap threshold. Keep the
            # long-pause breakdown as an additional view for d13.
            gaps.append(entry)
    maximum_gap = max((item["seconds"] for item in gaps), default=None)
    gap_winners = [item for item in gaps if item["seconds"] == maximum_gap] if maximum_gap is not None else []
    results["d12"] = _result(context, "d12", {"max_internal_gap_seconds": maximum_gap, "longest_gap": gap_winners[0] if gap_winners else None, "ties": gap_winners, "long_pauses_separate": pauses}, "seconds", partial=not context.config.chat_coverage or bool(context.coverage.undated_messages), evidence=tuple(key for item in gap_winners for key in (item["from_key"], item["to_key"])))
    returned = Counter()
    returned_keys = []
    for item in pauses:
        message = by_key[item["to_key"]]
        if message.actor_id is not None:
            returned[message.actor_id] += 1
            returned_keys.append(message.key)
    results["d13"] = _result(context, "d13", {"by_actor": dict(sorted(returned.items())), "long_pauses": pauses}, "returns", partial=not context.config.chat_coverage, evidence=returned_keys)

    reply_messages = [message for message in messages if message.reply_to is not None]
    resolved = [message for message in reply_messages if message.reply_to in by_key]
    results["d14"] = _result(context, "d14", {"reply_count": len(reply_messages), "resolved_count": len(resolved), "unresolved_count": len(reply_messages)-len(resolved), "by_actor": dict(sorted(Counter(_actor(message) for message in reply_messages).items()))}, "replies", partial=len(resolved) != len(reply_messages), evidence=tuple(message.key for message in reply_messages), numerator=len(reply_messages), denominator=len(messages) or None)

    # Questions are transparent candidates. ASR punctuation is not a reliable
    # question signal, so spoken-only candidates are marked partial.
    question_markers = re.compile(r"[?？]|\b(?:ли|неужели|разве)\b", re.IGNORECASE)
    question_by_actor = defaultdict(lambda: {"written_questions": 0, "spoken_questions": 0, "total_candidates": 0})
    q_evidence = []
    for message in messages:
        written = message.lexical_text("written")
        spoken = message.lexical_text("spoken")
        if written and question_markers.search(written):
            question_by_actor[_actor(message)]["written_questions"] += 1
            question_by_actor[_actor(message)]["total_candidates"] += 1
            q_evidence.append(message.key)
        if spoken and question_markers.search(spoken):
            question_by_actor[_actor(message)]["spoken_questions"] += 1
    results["d15"] = _result(context, "d15", {"by_actor": dict(sorted(question_by_actor.items())), "heuristic": "question punctuation or Russian marker ли/неужели/разве", "spoken_punctuation_is_not_reliable": True}, "messages", partial=True, evidence=q_evidence, warnings=("Question detection is a lexical heuristic; spoken punctuation is not reliable evidence.",))

    text_messages = [(message, message.lexical_text("written")) for message in messages if message.lexical_text("written")]
    max_chars = max((len(text) for _, text in text_messages), default=None)
    max_texts = [(message, text) for message, text in text_messages if len(text) == max_chars] if max_chars is not None else []
    results["d16"] = _result(context, "d16", {"characters": max_chars, "winners": [{"key": message.key, "actor_id": message.actor_id, "timestamp": message.timestamp, "text": text} for message, text in max_texts]}, "unicode_code_points", evidence=tuple(message.key for message, _ in max_texts))
    by_author = defaultdict(lambda: {"chars": 0, "nonempty_written_messages": 0, "all_messages": 0})
    for message in messages:
        entry = by_author[_actor(message)]
        entry["all_messages"] += 1
        text = message.lexical_text("written")
        entry["chars"] += len(text)
        if text:
            entry["nonempty_written_messages"] += 1
    for entry in by_author.values():
        entry["written_nonempty_mean_chars"] = entry["chars"] / entry["nonempty_written_messages"] if entry["nonempty_written_messages"] else None
        entry["mean_chars_all_messages"] = entry["chars"] / entry["all_messages"] if entry["all_messages"] else None
    results["d17"] = _result(context, "d17", {"by_actor": dict(sorted(by_author.items()))}, "characters_per_message", evidence=tuple(message.key for message in messages))
    edited = [message for message in messages if message.edited_at is not None]
    results["d18"] = _result(context, "d18", {"by_actor": dict(sorted(Counter(_actor(message) for message in edited).items())), "edited_count": len(edited), "history_completeness": "unknown_without_export_edit_history"}, "messages", partial=True, evidence=tuple(message.key for message in edited), warnings=("An absent edit marker does not prove the message was never edited.",))

    precise = [message for message in dated if _second_precision(message.timestamp_precision)]
    precise.sort(key=lambda item: (item.timestamp, _key_order(item.key)))
    pairs = []
    used_window = timedelta(seconds=5)
    left = 0
    for right, current in enumerate(precise):
        while precise[left].timestamp < current.timestamp - used_window:
            left += 1
        for previous in precise[left:right]:
            if previous.key.chat_id != current.key.chat_id or previous.key.account_id != current.key.account_id:
                continue
            if previous.actor_id is None or current.actor_id is None or previous.actor_id == current.actor_id:
                continue
            pairs.append((previous, current, (current.timestamp-previous.timestamp).total_seconds()))
    unique_messages = {message.key for previous, current, _ in pairs for message in (previous, current)}
    results["d19"] = _result(context, "d19", {"pair_count": len(pairs), "unique_message_count": len(unique_messages), "pairs": [{"first_key": a.key, "second_key": b.key, "difference_seconds": seconds} for a, b, seconds in pairs]}, "message_pairs", partial=len(precise) != len(dated) or not context.config.chat_coverage, evidence=tuple(sorted(unique_messages, key=_key_order)), numerator=len(pairs), denominator=len(dated) or None)

    return results
