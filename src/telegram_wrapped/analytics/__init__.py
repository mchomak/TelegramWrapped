"""Typed contracts and shared context for Telegram Wrapped analytics."""

from .context import AnalysisContext, ChatCoverageStatus, CoverageStats, DuplicateConflict
from .models import (
    AnalysisConfig,
    CoverageWindow,
    EvidenceRef,
    ForwardKind,
    Message,
    MessageKey,
    MetricResult,
    MetricStatus,
    Reaction,
)

__all__ = [
    "AnalysisConfig",
    "AnalysisContext",
    "ChatCoverageStatus",
    "CoverageStats",
    "CoverageWindow",
    "DuplicateConflict",
    "EvidenceRef",
    "ForwardKind",
    "Message",
    "MessageKey",
    "MetricResult",
    "MetricStatus",
    "Reaction",
]
