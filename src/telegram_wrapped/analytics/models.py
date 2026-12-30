"""Small, typed input and output contracts for local analytics.

The models intentionally contain normalized values. Parsing Telegram JSON and
reading media files belong to a later import layer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from math import isfinite
from types import MappingProxyType
from typing import Any, Mapping


class ForwardKind(StrEnum):
    NONE = "none"
    OWN = "own"
    OTHER = "other"
    UNKNOWN = "unknown"


class MetricStatus(StrEnum):
    COMPUTED = "computed"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    NOT_APPLICABLE = "not_applicable"
    DEFERRED = "deferred"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class MessageKey:
    """Stable Telegram identity; message IDs are only unique within a chat."""

    account_id: str | None
    chat_id: str
    message_id: str | int

    def __post_init__(self) -> None:
        if not self.chat_id or isinstance(self.message_id, bool) or str(self.message_id) == "":
            raise ValueError("message key requires chat_id and message_id")
        if self.account_id == "":
            raise ValueError("account_id must be None or non-empty")


@dataclass(frozen=True, slots=True)
class Reaction:
    """A reaction snapshot row and, when available, one recent event.

    `snapshot_count` is Telegram's exported tally. `actor_id` and
    `occurred_at` describe only a recent attributed event and must not be
    added to that tally. An unattributed remainder has no actor or timestamp.
    """

    target_key: MessageKey
    emoji: str
    snapshot_count: int | None = None
    actor_id: str | None = None
    occurred_at: datetime | None = None
    timestamp_precision: str | None = None
    reaction_id: str | None = None
    is_custom: bool = False

    def __post_init__(self) -> None:
        if not self.emoji:
            raise ValueError("reaction emoji/key must be non-empty")
        if self.snapshot_count is not None and (
            isinstance(self.snapshot_count, bool)
            or not isinstance(self.snapshot_count, int)
            or self.snapshot_count < 0
        ):
            raise ValueError("snapshot_count must be a non-negative integer or None")
        if self.occurred_at is not None and self.occurred_at.utcoffset() is None:
            raise ValueError("reaction timestamp must be timezone-aware")
        if self.occurred_at is None and self.timestamp_precision not in (None, "unknown"):
            raise ValueError("reaction precision requires a reaction timestamp")


@dataclass(frozen=True, slots=True)
class CoverageWindow:
    """A declared observed interval for one chat, independent of activity."""

    start: datetime | None = None
    end: datetime | None = None
    source: str | None = None
    complete: bool = False

    def __post_init__(self) -> None:
        for value in (self.start, self.end):
            if value is not None and value.utcoffset() is None:
                raise ValueError("coverage boundaries must be timezone-aware")
        if self.start is not None and self.end is not None and self.start.astimezone(timezone.utc) >= self.end.astimezone(timezone.utc):
            raise ValueError("coverage window must be non-empty and half-open")

    def contains(self, value: datetime) -> bool:
        instant = value.astimezone(timezone.utc)
        return (self.start is None or instant >= self.start.astimezone(timezone.utc)) and (self.end is None or instant < self.end.astimezone(timezone.utc))


@dataclass(frozen=True, slots=True)
class AnalysisConfig:
    timezone: str = "Europe/Moscow"
    period_start: datetime = datetime.fromisoformat("2025-12-01T00:00:00+03:00")
    period_end: datetime = datetime.fromisoformat("2027-01-01T00:00:00+03:00")
    gap_seconds: int = 10800
    long_gap_seconds: int = 86400
    owner_id: str | None = None
    mode: str = "combined"
    chat_coverage: Mapping[str | tuple[str | None, str], CoverageWindow] = field(default_factory=dict)

    def __post_init__(self) -> None:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown IANA timezone: {self.timezone}") from exc
        if self.period_start.utcoffset() is None or self.period_end.utcoffset() is None:
            raise ValueError("analysis period boundaries must be timezone-aware")
        if self.period_start.astimezone(timezone.utc) >= self.period_end.astimezone(timezone.utc):
            raise ValueError("analysis period must be half-open and non-empty")
        if self.gap_seconds <= 0 or self.long_gap_seconds < self.gap_seconds:
            raise ValueError("invalid session gap thresholds")
        if self.mode not in {"written", "spoken", "combined"}:
            raise ValueError("mode must be written, spoken, or combined")
        if any(not key or not isinstance(value, CoverageWindow) for key, value in self.chat_coverage.items()):
            raise ValueError("chat_coverage must map non-empty chat IDs to CoverageWindow")
        object.__setattr__(self, "chat_coverage", MappingProxyType(dict(self.chat_coverage)))


@dataclass(frozen=True, slots=True)
class Message:
    key: MessageKey
    actor_id: str | None = None
    actor_name: str | None = None
    chat_type: str = "unknown"
    timestamp: datetime | None = None
    timestamp_precision: str = "unknown"
    timestamp_source: str | None = None
    timestamp_raw: str | int | None = None
    message_type: str = "unknown"
    written_text: str = ""
    spoken_text: str = ""
    forwarded_text: str = ""
    asr_status: str | None = None
    asr_engine: str | None = None
    asr_model: str | None = None
    asr_media_sha256: str | None = None
    asr_result_job_id: str | None = None
    forward_kind: ForwardKind = ForwardKind.NONE
    origin_actor_id: str | None = None
    reply_to: MessageKey | None = None
    reactions: tuple[Reaction, ...] = ()
    duration_seconds: float | None = None
    media_size_bytes: int | None = None
    media_path: str | None = None
    media_type: str | None = None
    media_mime_type: str | None = None
    edited_at: datetime | None = None
    service: bool = False
    source_refs: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.timestamp is not None and self.timestamp.utcoffset() is None:
            raise ValueError("message timestamp must be timezone-aware")
        if self.edited_at is not None and self.edited_at.utcoffset() is None:
            raise ValueError("edited_at must be timezone-aware")
        if self.timestamp is None and self.timestamp_precision not in ("unknown", "missing"):
            raise ValueError("timestamp precision requires a parsed timestamp")
        if self.timestamp is not None and self.timestamp_precision in ("unknown", "missing"):
            raise ValueError("parsed timestamp requires known precision")
        if self.asr_status != "completed" and self.spoken_text:
            raise ValueError("spoken_text is accepted only for completed ASR")
        if self.forward_kind == ForwardKind.NONE and (self.forwarded_text or self.origin_actor_id is not None):
            raise ValueError("forward fields require a forward classification")
        if self.forward_kind == ForwardKind.OWN and (self.actor_id is None or self.origin_actor_id != self.actor_id):
            raise ValueError("own forward requires matching stable origin and sender IDs")
        if self.duration_seconds is not None and (not isfinite(self.duration_seconds) or self.duration_seconds < 0):
            raise ValueError("duration_seconds must be finite and non-negative")
        if self.media_size_bytes is not None and self.media_size_bytes < 0:
            raise ValueError("media_size_bytes must be non-negative")
        if any(reaction.target_key != self.key for reaction in self.reactions):
            raise ValueError("reaction target_key must match containing message")
        object.__setattr__(self, "source_refs", tuple(dict.fromkeys(self.source_refs)))
        object.__setattr__(self, "reactions", tuple(self.reactions))
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    def lexical_text(self, mode: str = "combined") -> str:
        """Return only author-attributable text in one corpus mode.

        `written_text` is authored text/commentation; forwarded body is kept in
        a separate field and included only for an ID-verified own forward.
        """
        if mode not in {"written", "spoken", "combined"}:
            raise ValueError("mode must be written, spoken, or combined")
        written = self.written_text
        if self.forward_kind == ForwardKind.OWN and self.origin_actor_id == self.actor_id:
            written = " ".join(part for part in (written, self.forwarded_text) if part)
        attributable = self.forward_kind in (ForwardKind.NONE, ForwardKind.OWN)
        if mode == "written":
            return written
        if mode == "spoken":
            return self.spoken_text if attributable else ""
        spoken = self.spoken_text if attributable else ""
        return " ".join(part for part in (written, spoken) if part)


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    key: MessageKey
    reaction_id: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class MetricResult:
    metric_id: str
    value: Any
    units: str
    status: MetricStatus
    method_version: str
    scope: Mapping[str, Any] = field(default_factory=dict)
    numerator: int | float | None = None
    denominator: int | float | None = None
    evidence: tuple[EvidenceRef | MessageKey, ...] = ()
    coverage: float | None = None
    warnings: tuple[str, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.metric_id or not self.method_version:
            raise ValueError("metric_id and method_version are required")
        if self.denominator is not None and self.denominator < 0:
            raise ValueError("denominator cannot be negative")
        if self.coverage is not None and (not isfinite(self.coverage) or not 0 <= self.coverage <= 1):
            raise ValueError("coverage must be between zero and one")
        object.__setattr__(self, "scope", MappingProxyType(dict(self.scope)))
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))
        object.__setattr__(self, "evidence", tuple(self.evidence))
        object.__setattr__(self, "warnings", tuple(self.warnings))


