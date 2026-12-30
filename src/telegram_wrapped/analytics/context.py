"""Shared deterministic preparation of normalized analytics input."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from .models import AnalysisConfig, Message, MessageKey, Reaction


@dataclass(frozen=True, slots=True)
class DuplicateConflict:
    key: MessageKey
    versions: tuple[Message, ...]


@dataclass(frozen=True, slots=True)
class ChatCoverageStatus:
    account_id: str | None
    chat_id: str
    declared: bool
    window_complete: bool
    covers_period: bool
    start: datetime | None = None
    end: datetime | None = None
    source: str | None = None

    @property
    def complete_period(self) -> bool:
        return self.declared and self.window_complete and self.covers_period


@dataclass(frozen=True, slots=True)
class CoverageStats:
    input_messages: int = 0
    retained_messages: int = 0
    dated_messages: int = 0
    undated_messages: int = 0
    outside_period_messages: int = 0
    outside_declared_coverage: int = 0
    excluded_service_messages: int = 0
    duplicate_copies: int = 0
    conflicted_keys: int = 0
    observed_chat_ids: tuple[tuple[str | None, str], ...] = ()
    declared_coverage_chat_ids: tuple[str | tuple[str | None, str], ...] = ()
    coverage_by_chat: tuple[ChatCoverageStatus, ...] = ()
    period_coverage_complete: bool = False

    @property
    def dated_fraction(self) -> float | None:
        if self.retained_messages == 0:
            return None
        return self.dated_messages / self.retained_messages

    @property
    def period_coverage_warning(self) -> str | None:
        if self.period_coverage_complete:
            return None
        return "Complete declared coverage of the configured analysis period is unknown or incomplete for one or more chats."


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    """Deterministic filtered messages plus explicit uncertainty accounting."""

    config: AnalysisConfig
    messages: tuple[Message, ...]
    conflicts: tuple[DuplicateConflict, ...]
    coverage: CoverageStats

    @classmethod
    def from_messages(cls, messages: Any, config: AnalysisConfig | None = None) -> "AnalysisContext":
        """Dedupe, filter service/window, and preserve unresolved duplicates.

        Identical copies of one stable key collapse while retaining all source
        references. Conflicting copies are removed from metric input and kept
        intact in `conflicts`; callers should surface these as partial coverage.
        Untimestamped messages remain available for non-temporal counts and
        are separately excluded by `dated_messages`.
        """
        config = config or AnalysisConfig()
        zone = ZoneInfo(config.timezone)
        incoming = tuple(messages)
        groups: dict[MessageKey, list[Message]] = {}
        for message in incoming:
            if not isinstance(message, Message):
                raise TypeError("AnalysisContext accepts normalized Message values only")
            groups.setdefault(message.key, []).append(message)

        conflicts: list[DuplicateConflict] = []
        unique: list[Message] = []
        duplicate_copies = 0
        for key, versions in groups.items():
            first = versions[0]
            comparable = [replace(item, source_refs=()) for item in versions]
            if any(item != comparable[0] for item in comparable[1:]):
                conflicts.append(DuplicateConflict(key, tuple(versions)))
                continue
            refs = tuple(dict.fromkeys(ref for item in versions for ref in item.source_refs))
            unique.append(replace(first, source_refs=refs))
            duplicate_copies += len(versions) - 1

        retained: list[Message] = []
        outside_period = outside_coverage = excluded_service = 0
        dated = undated = 0
        start_period = config.period_start.astimezone(timezone.utc)
        end_period = config.period_end.astimezone(timezone.utc)
        for message in unique:
            if message.service:
                excluded_service += 1
                continue
            if message.timestamp is None:
                undated += 1
                retained.append(message)
                continue
            instant = message.timestamp.astimezone(timezone.utc)
            if not (start_period <= instant < end_period):
                outside_period += 1
                continue
            window = config.chat_coverage.get((message.key.account_id, message.key.chat_id))
            if window is None:
                window = config.chat_coverage.get(message.key.chat_id)
            if window is not None:
                start = window.start.astimezone(timezone.utc) if window.start else None
                end = window.end.astimezone(timezone.utc) if window.end else None
                if (start is not None and instant < start) or (end is not None and instant >= end):
                    outside_coverage += 1
                    continue
            dated += 1
            retained.append(message)

        retained.sort(key=lambda item: (
            item.timestamp is None,
            item.timestamp.astimezone(timezone.utc) if item.timestamp is not None else datetime.max.replace(tzinfo=timezone.utc),
            item.key.account_id or "",
            item.key.chat_id,
            str(item.key.message_id),
        ))
        observed_chat_ids = {(item.key.account_id, item.key.chat_id) for item in incoming if not item.service}
        relevant_chat_ids = set(observed_chat_ids)
        for key in config.chat_coverage:
            if isinstance(key, tuple):
                relevant_chat_ids.add(key)
            elif not any(chat_id == key for _, chat_id in observed_chat_ids):
                relevant_chat_ids.add((None, key))
        period_start = config.period_start.astimezone(timezone.utc)
        period_end = config.period_end.astimezone(timezone.utc)
        coverage_by_chat: list[ChatCoverageStatus] = []
        for account_id, chat_id in sorted(relevant_chat_ids, key=repr):
            window = config.chat_coverage.get((account_id, chat_id))
            if window is None:
                window = config.chat_coverage.get(chat_id)
            if window is None:
                coverage_by_chat.append(ChatCoverageStatus(account_id, chat_id, False, False, False))
                continue
            start = window.start.astimezone(timezone.utc) if window.start else None
            end = window.end.astimezone(timezone.utc) if window.end else None
            covers_period = start is not None and end is not None and start <= period_start and end >= period_end
            coverage_by_chat.append(ChatCoverageStatus(account_id, chat_id, True, window.complete,
                                                       covers_period, start, end, window.source))
        period_coverage_complete = bool(coverage_by_chat) and all(item.complete_period for item in coverage_by_chat)
        coverage = CoverageStats(
            input_messages=len(incoming),
            retained_messages=len(retained),
            dated_messages=dated,
            undated_messages=undated,
            outside_period_messages=outside_period,
            outside_declared_coverage=outside_coverage,
            excluded_service_messages=excluded_service,
            duplicate_copies=duplicate_copies,
            conflicted_keys=len(conflicts),
            observed_chat_ids=tuple(sorted(observed_chat_ids, key=repr)),
            declared_coverage_chat_ids=tuple(sorted(config.chat_coverage, key=repr)),
            coverage_by_chat=tuple(coverage_by_chat),
            period_coverage_complete=period_coverage_complete,
        )
        return cls(config, tuple(retained), tuple(conflicts), coverage)

    @property
    def dated_messages(self) -> tuple[Message, ...]:
        return tuple(message for message in self.messages if message.timestamp is not None)

    @property
    def covered_dates(self) -> tuple[Any, ...]:
        zone = ZoneInfo(self.config.timezone)
        return tuple(sorted({message.timestamp.astimezone(zone).date() for message in self.dated_messages}))

    @property
    def by_actor(self) -> Mapping[str | None, tuple[Message, ...]]:
        groups: dict[str | None, list[Message]] = {}
        for message in self.messages:
            groups.setdefault(message.actor_id, []).append(message)
        return MappingProxyType({actor: tuple(items) for actor, items in groups.items()})

    @property
    def by_local_date(self) -> Mapping[Any, tuple[Message, ...]]:
        zone = ZoneInfo(self.config.timezone)
        groups: dict[Any, list[Message]] = {}
        for message in self.dated_messages:
            groups.setdefault(message.timestamp.astimezone(zone).date(), []).append(message)
        return MappingProxyType({day: tuple(items) for day, items in sorted(groups.items())})

    @property
    def reactions(self) -> tuple[Reaction, ...]:
        return tuple(reaction for message in self.messages for reaction in message.reactions)

    @property
    def excluded_service_count(self) -> int:
        return self.coverage.excluded_service_messages
