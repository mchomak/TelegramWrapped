"""Session, turn and response analysis following METRICS_DEFINITIONS RESP.

This module consumes normalized messages only. It never parses Telegram JSON or
reads media. Reaction snapshot counts are not treated as dated reaction events.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Mapping

from .models import AnalysisConfig, Message, MessageKey


@dataclass(frozen=True)
class ConversationSession:
    session_id: str
    chat_id: str
    message_keys: tuple[MessageKey, ...]
    start_at: datetime
    end_at: datetime
    incomplete_left: bool = False
    incomplete_right: bool = False


@dataclass(frozen=True)
class ConversationTurn:
    turn_id: str
    session_id: str
    chat_id: str
    actor_id: str
    message_keys: tuple[MessageKey, ...]
    start_at: datetime
    end_at: datetime


@dataclass(frozen=True)
class ResponseObservation:
    source_turn_id: str
    responding_actor_id: str
    kind: str
    event_id: str
    target_key: MessageKey
    elapsed_seconds: int
    event_at: datetime
    target_at: datetime
    chat_id: str
    direction: str
    warning: str | None = None


@dataclass(frozen=True)
class ResponseExclusion:
    reason: str
    chat_id: str | None = None
    event_id: str | None = None
    target_key: MessageKey | None = None
    detail: str | None = None


@dataclass(frozen=True)
class ConversationStructure:
    sessions: tuple[ConversationSession, ...]
    turns: tuple[ConversationTurn, ...]
    exclusions: tuple[ResponseExclusion, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class ResponseAnalysis(ConversationStructure):
    candidates: tuple[ResponseObservation, ...]
    selected: tuple[ResponseObservation, ...]
    selected_by_kind: Mapping[str, tuple[ResponseObservation, ...]]
    pair_counts: Mapping[str, int]


def _key_order(key: MessageKey) -> tuple[str, str, str]:
    return (key.account_id or "", key.chat_id, str(key.message_id))


def _chat_id(key: MessageKey) -> str:
    """Return an account-safe identity used to group events."""
    return f"{key.account_id or ''}\x1f{key.chat_id}"


def _has_second_precision(value: str | None) -> bool:
    if value is None:
        return False
    value = value.casefold().replace("-", "_")
    return value in {"second", "seconds", "second_precision", "unix_second", "1s", "s"}


def _in_period(value: datetime, config: AnalysisConfig) -> bool:
    return config.period_start <= value < config.period_end


def _coverage_ok(chat_id: str, value: datetime, config: AnalysisConfig) -> bool:
    """Check declared coverage when available; absent coverage stays unknown."""
    account_id, bare_chat = chat_id.split("\x1f", 1) if "\x1f" in chat_id else ("", chat_id)
    coverage = config.chat_coverage.get((account_id or None, bare_chat))
    if coverage is None:
        coverage = config.chat_coverage.get(chat_id)
    if coverage is None and "\x1f" in chat_id:
        coverage = config.chat_coverage.get(chat_id.split("\x1f", 1)[1])
    if coverage is None:
        # The user may run with only an observed window. Keep the observation,
        # while the result carries a warning that archive completeness is unknown.
        return True
    return coverage.contains(value)


def _coverage_window(chat_id: str, config: AnalysisConfig):
    account_id, bare_chat = chat_id.split("\x1f", 1) if "\x1f" in chat_id else ("", chat_id)
    coverage = config.chat_coverage.get((account_id or None, bare_chat))
    if coverage is None:
        coverage = config.chat_coverage.get(chat_id)
    if coverage is None and "\x1f" in chat_id:
        coverage = config.chat_coverage.get(chat_id.split("\x1f", 1)[1])
    return coverage


def _coverage_complete_for_period(chat_id: str, config: AnalysisConfig) -> bool:
    coverage = _coverage_window(chat_id, config)
    return bool(
        coverage is not None
        and coverage.complete
        and coverage.start is not None
        and coverage.start <= config.period_start
        and coverage.end is not None
        and coverage.end >= config.period_end
    )


def build_sessions_and_turns(
    messages: Iterable[Message], config: AnalysisConfig
) -> ConversationStructure:
    """Build chat sessions and maximal same-author turns.

    Sessions split at a gap greater than or equal to ``gap_seconds``. Missing
    timestamps do not get a fabricated position and are reported explicitly.
    Stable IDs only make ordering deterministic; equal-time ordering remains
    uncertain and is called out by the returned warnings.
    """
    by_chat: dict[str, list[Message]] = defaultdict(list)
    exclusions: list[ResponseExclusion] = []
    warnings: list[str] = []
    incoming: dict[MessageKey, list[Message]] = defaultdict(list)
    for message in messages:
        incoming[message.key].append(message)

    for key, copies in incoming.items():
        if any(copy != copies[0] for copy in copies[1:]):
            exclusions.append(ResponseExclusion("duplicate_key_conflict", _chat_id(key), str(key.message_id), key))
            continue
        if len(copies) > 1:
            exclusions.extend(
                ResponseExclusion("duplicate_message_key", _chat_id(key), str(key.message_id), key)
                for _ in copies[1:]
            )
        message = copies[0]
        if message.service:
            exclusions.append(ResponseExclusion("service_message", _chat_id(key), str(key.message_id), key))
            continue
        if message.timestamp is None:
            exclusions.append(ResponseExclusion("missing_timestamp", _chat_id(key), str(key.message_id), key))
            continue
        if message.timestamp.tzinfo is None or message.timestamp.utcoffset() is None:
            exclusions.append(ResponseExclusion("naive_timestamp", _chat_id(key), str(key.message_id), key))
            continue
        chat_id = _chat_id(key)
        if not _coverage_ok(chat_id, message.timestamp, config):
            exclusions.append(ResponseExclusion("outside_coverage", chat_id, str(key.message_id), key))
            continue
        if not _in_period(message.timestamp, config):
            exclusions.append(ResponseExclusion("outside_period_context_only", chat_id, str(key.message_id), key))
        # Keep in-coverage context outside the requested range so the first
        # in-range session/turn can be recognized correctly. Events themselves
        # are filtered by _in_period in add_candidate.
        by_chat[chat_id].append(message)

    sessions: list[ConversationSession] = []
    turns: list[ConversationTurn] = []
    for chat_id in sorted(by_chat):
        ordered = sorted(by_chat[chat_id], key=lambda item: (item.timestamp, _key_order(item.key)))
        if any(a.timestamp == b.timestamp for a, b in zip(ordered, ordered[1:])):
            warnings.append(f"equal_timestamp_order_unknown:{chat_id}")
        chunks: list[list[Message]] = []
        for message in ordered:
            if not chunks or (message.timestamp - chunks[-1][-1].timestamp).total_seconds() >= config.gap_seconds:
                chunks.append([message])
            else:
                chunks[-1].append(message)

        for session_index, chunk in enumerate(chunks):
            session_id = f"{chat_id}\x1fs{session_index}:{chunk[0].key.message_id}"
            coverage = _coverage_window(chat_id, config)
            left_context = session_index > 0 or chunk[0].timestamp < config.period_start or bool(
                coverage is not None and coverage.complete and coverage.start is not None
                and coverage.start <= config.period_start
            )
            right_context = session_index < len(chunks) - 1 or chunk[-1].timestamp >= config.period_end or bool(
                coverage is not None and coverage.complete and coverage.end is not None
                and coverage.end >= config.period_end
            )
            session = ConversationSession(
                session_id=session_id,
                chat_id=chat_id,
                message_keys=tuple(m.key for m in chunk),
                start_at=chunk[0].timestamp,
                end_at=chunk[-1].timestamp,
                incomplete_left=not left_context,
                incomplete_right=not right_context,
            )
            sessions.append(session)

            turn_chunks: list[list[Message]] = []
            for message in chunk:
                if not message.actor_id:
                    exclusions.append(ResponseExclusion("unknown_actor_turn", chat_id, str(message.key.message_id), message.key))
                    # A missing actor breaks an author turn; it is not evidence
                    # that the previous author continued.
                    turn_chunks.append([])
                    continue
                if turn_chunks and turn_chunks[-1] and turn_chunks[-1][-1].actor_id == message.actor_id:
                    turn_chunks[-1].append(message)
                else:
                    turn_chunks.append([message])
            for turn_index, turn_chunk in enumerate(filter(None, turn_chunks)):
                turn_id = f"{session_id}\x1ft{turn_index}:{turn_chunk[0].key.message_id}"
                turns.append(
                    ConversationTurn(
                        turn_id=turn_id,
                        session_id=session_id,
                        chat_id=chat_id,
                        actor_id=turn_chunk[0].actor_id,
                        message_keys=tuple(m.key for m in turn_chunk),
                        start_at=turn_chunk[0].timestamp,
                        end_at=turn_chunk[-1].timestamp,
                    )
                )

    return ConversationStructure(tuple(sessions), tuple(turns), tuple(exclusions), tuple(sorted(set(warnings))))


def analyze_responses(messages: Iterable[Message], config: AnalysisConfig) -> ResponseAnalysis:
    """Find explicit, dated-reaction and personal implicit responses.

    For each (source turn, responding actor), retain the first eligible event
    of each kind and also the first event overall. Ties use explicit > reaction
    > implicit, then stable event ID. Snapshot-only or undated reactions never
    contribute a duration.
    """
    message_list = tuple(messages)
    structure = build_sessions_and_turns(message_list, config)
    turn_by_message: dict[MessageKey, ConversationTurn] = {}
    for turn in structure.turns:
        for key in turn.message_keys:
            turn_by_message[key] = turn
    valid_keys = set(turn_by_message)
    message_by_key = {message.key: message for message in message_list if message.key in valid_keys}

    candidates: list[ResponseObservation] = []
    exclusions = list(structure.exclusions)
    warnings = list(structure.warnings)
    seen_event_assignment: set[tuple[str, str, str]] = set()

    def add_candidate(kind: str, source_turn: ConversationTurn, responder: str, event_id: str,
                      target_key: MessageKey, target_at: datetime, event_at: datetime,
                      event_precision: str | None) -> None:
        elapsed_float = (event_at - target_at).total_seconds()
        if elapsed_float < 0:
            exclusions.append(ResponseExclusion("negative_elapsed", source_turn.chat_id, event_id, target_key))
            return
        elapsed = int(elapsed_float)
        if elapsed_float != elapsed:
            exclusions.append(ResponseExclusion("subsecond_elapsed", source_turn.chat_id, event_id, target_key))
            return
        if elapsed >= config.gap_seconds:
            reason = "late_long_gap" if elapsed >= config.long_gap_seconds else "late_or_cross_session"
            exclusions.append(ResponseExclusion(reason, source_turn.chat_id, event_id, target_key, str(elapsed)))
            return
        target = message_by_key.get(target_key)
        if target is None or target.timestamp is None:
            exclusions.append(ResponseExclusion("target_unavailable", source_turn.chat_id, event_id, target_key))
            return
        if not _has_second_precision(target.timestamp_precision) or not _has_second_precision(event_precision):
            exclusions.append(ResponseExclusion("insufficient_timestamp_precision", source_turn.chat_id, event_id, target_key))
            return
        if not _in_period(event_at, config) or not _in_period(target_at, config):
            exclusions.append(ResponseExclusion("outside_period", source_turn.chat_id, event_id, target_key))
            return
        if not _coverage_ok(source_turn.chat_id, event_at, config) or not _coverage_ok(source_turn.chat_id, target_at, config):
            exclusions.append(ResponseExclusion("outside_coverage", source_turn.chat_id, event_id, target_key))
            return
        assignment = (event_id, source_turn.turn_id, responder)
        if assignment in seen_event_assignment:
            exclusions.append(ResponseExclusion("event_already_assigned", source_turn.chat_id, event_id, target_key))
            return
        seen_event_assignment.add(assignment)
        candidates.append(
            ResponseObservation(
                source_turn_id=source_turn.turn_id,
                responding_actor_id=responder,
                kind=kind,
                event_id=event_id,
                target_key=target_key,
                elapsed_seconds=elapsed,
                event_at=event_at,
                target_at=target_at,
                chat_id=source_turn.chat_id,
                direction=f"{source_turn.actor_id}->{responder}",
                warning="archive_coverage_unknown" if _coverage_window(source_turn.chat_id, config) is None else None,
            )
        )

    # Explicit replies attach to the target message's turn. An unresolved
    # explicit target is not silently treated as an implicit reply.
    explicit_event_keys: set[MessageKey] = set()
    for message in message_list:
        if message.reply_to is None:
            continue
        if message.key not in valid_keys:
            continue
        explicit_event_keys.add(message.key)
        if _chat_id(message.key) != _chat_id(message.reply_to):
            exclusions.append(ResponseExclusion("explicit_cross_chat", _chat_id(message.key), str(message.key.message_id), message.reply_to))
            continue
        source_turn = turn_by_message.get(message.reply_to)
        if source_turn is None:
            exclusions.append(ResponseExclusion("explicit_target_unavailable", _chat_id(message.key), str(message.key.message_id), message.reply_to))
            continue
        if not message.actor_id or message.actor_id == source_turn.actor_id:
            exclusions.append(ResponseExclusion("explicit_self_or_unknown_actor", source_turn.chat_id, str(message.key.message_id), message.reply_to))
            continue
        if message.timestamp is None:
            exclusions.append(ResponseExclusion("missing_timestamp", source_turn.chat_id, str(message.key.message_id), message.reply_to))
            continue
        target = message_by_key.get(message.reply_to)
        if target is None or target.timestamp is None:
            exclusions.append(ResponseExclusion("explicit_target_unavailable", source_turn.chat_id, str(message.key.message_id), message.reply_to))
            continue
        add_candidate("explicit", source_turn, message.actor_id, str(message.key.message_id), message.reply_to, target.timestamp, message.timestamp, message.timestamp_precision)

    # Dated reactions point directly at the target message, then its turn.
    for message in message_list:
        for reaction in message.reactions:
            source_turn = turn_by_message.get(reaction.target_key)
            if source_turn is None:
                continue
            if reaction.actor_id is None or reaction.occurred_at is None:
                exclusions.append(ResponseExclusion("reaction_missing_actor_or_timestamp", source_turn.chat_id, reaction.reaction_id, reaction.target_key))
                continue
            if reaction.actor_id == source_turn.actor_id:
                exclusions.append(ResponseExclusion("self_reaction", source_turn.chat_id, reaction.reaction_id, reaction.target_key))
                continue
            target = message_by_key.get(reaction.target_key)
            if target is None or target.timestamp is None:
                exclusions.append(ResponseExclusion("reaction_target_unavailable", source_turn.chat_id, reaction.reaction_id, reaction.target_key))
                continue
            if not _has_second_precision(reaction.timestamp_precision):
                exclusions.append(ResponseExclusion("insufficient_timestamp_precision", source_turn.chat_id, reaction.reaction_id, reaction.target_key))
                continue
            add_candidate(
                "reaction", source_turn, reaction.actor_id,
                reaction.reaction_id or f"reaction:{reaction.target_key.message_id}:{reaction.emoji}:{reaction.actor_id}",
                reaction.target_key, target.timestamp, reaction.occurred_at, reaction.timestamp_precision,
            )

    # A personal implicit response is the first message in the next turn.
    # Exact timestamp ties are order-ambiguous and are not assigned implicitly.
    turns_by_session: dict[str, list[ConversationTurn]] = defaultdict(list)
    for turn in structure.turns:
        turns_by_session[turn.session_id].append(turn)
    for session_id, turns in turns_by_session.items():
        turns.sort(key=lambda item: (item.start_at, item.turn_id))
        for source_turn, next_turn in zip(turns, turns[1:]):
            if source_turn.actor_id == next_turn.actor_id:
                continue
            if source_turn.chat_id != next_turn.chat_id:
                continue
            if next_turn.start_at == source_turn.end_at:
                exclusions.append(ResponseExclusion("implicit_timestamp_tie_ambiguous", source_turn.chat_id, str(next_turn.message_keys[0].message_id), source_turn.message_keys[-1]))
                continue
            chat_type = message_by_key[next_turn.message_keys[0]].chat_type
            if chat_type != "personal":
                exclusions.append(ResponseExclusion("implicit_disabled_for_group", source_turn.chat_id, str(next_turn.message_keys[0].message_id), source_turn.message_keys[-1]))
                continue
            first_message = message_by_key[next_turn.message_keys[0]]
            if first_message.key in explicit_event_keys:
                # Explicit linkage wins for this concrete event. It must not
                # also be attributed to the preceding turn by adjacency.
                continue
            add_candidate(
                "implicit", source_turn, next_turn.actor_id,
                str(first_message.key.message_id), source_turn.message_keys[-1],
                source_turn.end_at, first_message.timestamp, first_message.timestamp_precision,
            )

    # First eligible candidate of each kind for each source-turn/responding
    # actor pair. Then first overall with deterministic explicit/reaction/
    # implicit precedence for equal event timestamps.
    kind_priority = {"explicit": 0, "reaction": 1, "implicit": 2}
    by_pair_kind: dict[tuple[str, str, str], list[ResponseObservation]] = defaultdict(list)
    for candidate in candidates:
        by_pair_kind[(candidate.source_turn_id, candidate.responding_actor_id, candidate.kind)].append(candidate)

    selected_by_kind: dict[str, list[ResponseObservation]] = defaultdict(list)
    pair_options: dict[tuple[str, str], list[ResponseObservation]] = defaultdict(list)
    for (turn_id, actor_id, kind), options in by_pair_kind.items():
        first = min(options, key=lambda item: (item.event_at, item.event_id))
        selected_by_kind[kind].append(first)
        pair_options[(turn_id, actor_id)].append(first)
    selected = [
        min(options, key=lambda item: (item.event_at, kind_priority[item.kind], item.event_id))
        for options in pair_options.values()
    ]
    selected.sort(key=lambda item: (item.event_at, item.chat_id, item.source_turn_id, item.responding_actor_id))
    for kind in ("explicit", "reaction", "implicit"):
        selected_by_kind.setdefault(kind, [])
    for kind in selected_by_kind:
        selected_by_kind[kind].sort(key=lambda item: (item.event_at, item.chat_id, item.source_turn_id, item.responding_actor_id))

    if not config.chat_coverage:
        warnings.append("chat_coverage_unknown")
    counts = {
        "candidate": len(candidates),
        "selected_any": len(selected),
        **{f"selected_{kind}": len(values) for kind, values in selected_by_kind.items()},
        "excluded": len(exclusions),
    }
    return ResponseAnalysis(
        sessions=structure.sessions,
        turns=structure.turns,
        exclusions=tuple(exclusions),
        warnings=tuple(sorted(set(warnings))),
        candidates=tuple(candidates),
        selected=tuple(selected),
        selected_by_kind={kind: tuple(values) for kind, values in selected_by_kind.items()},
        pair_counts=counts,
    )
