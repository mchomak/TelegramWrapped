"""Stable catalog registry and explicit metric group dispatch."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping

from .context import AnalysisContext
from .models import MetricResult, MetricStatus
from .quantitative import compute_quantitative
from .habits import compute_habits
from .media_reactions import compute_media_reactions
from .lexical import LexicalOptions, compute_lexical


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    metric_id: str
    level: int


_LEVEL_1 = (
    "a1 a2 a4 a6 a7 a10 "
    "b1 b2 b3 b4 b5 b6 b7 b8 b9 b10 b11 b12 b13 b14 "
    "c1 c2 c3 c4 c5 c8 c10 c11 c16 c17 "
    "d1 d2 d3 d4 d5 d6 d7 d8 d9 d10 d11 d12 d13 d14 d16 d17 d18 d19 "
    "e1 e2 e3 e5 e10 e11 e12 e13 e14 "
    "h1 h2 h3 h4 h5 h6 h11 h13 h14 i23"
).split()
_LEVEL_2 = (
    "a3 a5 a8 a9 c6 c7 d15 e6 e7 e8 e9 "
    "f1 f2 f3 f5 f7 f8 f9 f10 f11 f12 f15 f16 f17 f18 f20 "
    "g1 g2 g3 g4 g5 g6 g7 g8 g9 g10 g11 g12 g13 g14 g15 i9 i10"
).split()
_LEVEL_3 = "i1 i2 i3 i4 i5 i6 i7 i8 i14 i15 i16 i17 i18 i19 i20 i21 i22 i24 i25 f6".split()
_LEVEL_4 = "e15 f4 j1 j2 j3 j4 j5 j6 j7 j8 j9 j10".split()

METRIC_DEFINITIONS: Mapping[str, MetricDefinition] = {
    metric_id: MetricDefinition(metric_id, level)
    for level, ids in ((1, _LEVEL_1), (2, _LEVEL_2), (3, _LEVEL_3), (4, _LEVEL_4))
    for metric_id in ids
}


def _unavailable(context: AnalysisContext, metric_id: str) -> MetricResult:
    definition = METRIC_DEFINITIONS[metric_id]
    if definition.level >= 3:
        return MetricResult(metric_id, None, "unknown", MetricStatus.DEFERRED, "registry-1.0",
                            scope={"level": definition.level}, coverage=context.coverage.dated_fraction,
                            warnings=("This metric belongs to a deferred analytics level.",))
    return MetricResult(metric_id, None, "unknown", MetricStatus.UNAVAILABLE, "registry-1.0",
                        scope={"level": definition.level}, coverage=context.coverage.dated_fraction,
                        warnings=("No implementation is registered for this metric yet.",))


_GROUPS: tuple[Callable[[AnalysisContext], dict[str, MetricResult]], ...] = (
    compute_quantitative,
    compute_habits,
    compute_media_reactions,
)


def compute_all(context: AnalysisContext, *, lexical_options: LexicalOptions | None = None) -> dict[str, MetricResult]:
    """Compute registered groups and emit honest statuses for every catalog ID.

    Group implementations are invoked explicitly. Errors from implemented
    functions propagate to the caller; they are not converted to unavailable.
    """
    if not isinstance(context, AnalysisContext):
        raise TypeError("compute_all expects AnalysisContext")
    results: dict[str, MetricResult] = {}
    for calculate in _GROUPS:
        group = calculate(context)
        if not isinstance(group, dict):
            raise TypeError(f"{calculate.__name__} must return dict[str, MetricResult]")
        for metric_id, result in group.items():
            if metric_id not in METRIC_DEFINITIONS:
                raise ValueError(f"implementation returned unknown metric ID: {metric_id}")
            if metric_id in results:
                raise ValueError(f"duplicate metric result: {metric_id}")
            if not isinstance(result, MetricResult) or result.metric_id != metric_id:
                raise TypeError(f"invalid result for metric {metric_id}")
            results[metric_id] = result
    group = compute_lexical(context, lexical_options)
    if not isinstance(group, dict):
        raise TypeError("compute_lexical must return dict[str, MetricResult]")
    for metric_id, result in group.items():
        if metric_id not in METRIC_DEFINITIONS:
            raise ValueError(f"implementation returned unknown metric ID: {metric_id}")
        if metric_id in results:
            raise ValueError(f"duplicate metric result: {metric_id}")
        if not isinstance(result, MetricResult) or result.metric_id != metric_id:
            raise TypeError(f"invalid result for metric {metric_id}")
        results[metric_id] = result
    for metric_id in METRIC_DEFINITIONS:
        results.setdefault(metric_id, _unavailable(context, metric_id))
    return results


def get_metric(metric_id: str, context: AnalysisContext, *, lexical_options: LexicalOptions | None = None) -> MetricResult:
    """Return one metric by running the same explicit group registry."""
    if metric_id not in METRIC_DEFINITIONS:
        raise KeyError(metric_id)
    return compute_all(context, lexical_options=lexical_options)[metric_id]
