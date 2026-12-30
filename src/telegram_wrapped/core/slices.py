"""Conservative projections from one analysis of the complete chat context.

Only projections explicitly present in existing results are supported. This
module does not filter messages before response/session computation, infer
missing zeroes, or implement a cache. All other slices are not applicable.
"""
from dataclasses import replace
import re
from ..analytics.models import AnalysisConfig, MetricStatus
from ..analytics.context import AnalysisContext
from ..analytics.responses import analyze_responses
from zoneinfo import ZoneInfo
from .runner import run_analysis


def calculate_slices(messages, config: AnalysisConfig, *, author_id=None, month=None, lexical_options=None):
    if not isinstance(config, AnalysisConfig):
        raise TypeError('config must be AnalysisConfig')
    if author_id is not None and (not isinstance(author_id, str) or not author_id):
        raise ValueError('author_id must be a non-empty stable ID')
    if month is not None and (not isinstance(month, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month)):
        raise ValueError('month must be YYYY-MM')
    results = run_analysis(messages, config, lexical_options=lexical_options)
    if author_id is None and month is None:
        return results
    sliced = {}
    response = None
    for metric_id, result in results.items():
        if result.status == MetricStatus.DEFERRED:
            sliced[metric_id] = result
            continue
        scope = dict(result.scope) | {'slice_author_id': author_id, 'slice_month': month}
        if metric_id in ('d3', 'd4', 'd5') and author_id is not None and author_id != 'unknown':
            if response is None:
                context = AnalysisContext.from_messages(messages, config)
                response = analyze_responses(context.messages, config)
            selected = [item for item in response.selected if item.responding_actor_id == author_id and
                        (month is None or item.event_at.astimezone(ZoneInfo(config.timezone)).strftime('%Y-%m') == month)]
            delays = sorted(item.elapsed_seconds for item in selected)
            if not delays:
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                    numerator=None, denominator=None, evidence=(), scope=scope, details={},
                    warnings=result.warnings + ('No observed response for this sender or month.',))
                continue
            if metric_id == 'd3':
                by_kind = {}
                for kind in ('implicit', 'explicit', 'reaction'):
                    values = sorted(item.elapsed_seconds for item in selected if item.kind == kind)
                    by_kind[kind] = {'observations': len(values), 'median_seconds': (values[(len(values)-1)//2] + values[len(values)//2]) / 2 if values else None, 'values_seconds': values}
                value = {'median_seconds': (delays[(len(delays)-1)//2] + delays[len(delays)//2]) / 2, 'observations': len(delays), 'by_kind': by_kind}
                numerator = None
            elif metric_id == 'd4':
                numerator = sum(delay < 60 for delay in delays)
                value = {'fast_count': numerator, 'eligible_count': len(delays), 'fraction': numerator / len(delays), 'threshold_seconds': 60}
            else:
                numerator = None
                value = {'max_seconds': delays[-1], 'winners': [{'source_turn_id': item.source_turn_id, 'responding_actor_id': item.responding_actor_id, 'kind': item.kind, 'target_key': item.target_key, 'event_id': item.event_id, 'elapsed_seconds': item.elapsed_seconds} for item in selected if item.elapsed_seconds == delays[-1]], 'late_exclusions': [item for item in response.exclusions if item.reason.startswith('late_')]}
            sliced[metric_id] = replace(result, value=value, numerator=numerator,
                denominator=len(delays) if metric_id != 'd5' else None, evidence=tuple(item.target_key for item in selected if metric_id != 'd5' or item.elapsed_seconds == delays[-1]),
                scope=scope, details={}, warnings=result.warnings + ('Responses are selected from the full chat and attributed to the responding sender.',))
            continue
        if metric_id in ('d1', 'd2', 'd7', 'd13', 'd14', 'd15', 'd17', 'd18', 'e11', 'h1', 'h4') and month is None and author_id is not None and author_id != 'unknown':
            projection = result.value if hasattr(result.value, 'get') else {}
            actors = projection.get('by_actor', {})
            value = actors.get(author_id) if hasattr(actors, 'get') else None
            if value is None or result.status in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.NOT_APPLICABLE):
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                    numerator=None, denominator=None, evidence=(), scope=scope, details={},
                    warnings=result.warnings + ('No observed projection for this sender.',))
            else:
                sliced[metric_id] = replace(result, value=value, numerator=None, denominator=None,
                    evidence=(), scope=scope, details={}, warnings=result.warnings + ('Coverage refers to the whole chat.',))
            continue
        source = result
        data = None
        if metric_id in ('f2', 'g1') and month is None and author_id is not None:
            projection = result.value if hasattr(result.value, 'get') else {}
            actors = projection if metric_id == 'f2' else projection.get('by_actor', {})
            value = actors.get(author_id) if hasattr(actors, 'get') and author_id != 'unknown' else None
            blocked = result.status in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE,
                                        MetricStatus.NOT_APPLICABLE)
            if blocked or value is None:
                status = result.status if blocked else MetricStatus.UNAVAILABLE
                sliced[metric_id] = replace(result, value=None, status=status,
                    numerator=None, denominator=None, evidence=(), scope=scope, details={},
                    warnings=result.warnings + ('Author projection is unavailable or identity is ambiguous; zero is not inferred.',))
            else:
                sliced[metric_id] = replace(result, value=value, numerator=None, denominator=None,
                    evidence=(), scope=scope, details={}, warnings=result.warnings +
                    ('Coverage refers to the whole chat; the sender is not necessarily the recorded speaker.',))
            continue
        if author_id == 'unknown' and metric_id in ('a1', 'a2', 'a3', 'a4', 'c1', 'c2', 'c3', 'c5', 'c6', 'c10', 'c16'):
            sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                numerator=None, denominator=None, evidence=(), scope=scope, details={},
                warnings=result.warnings + ('Author identity is ambiguous with the unknown-author sentinel.',))
            continue
        if metric_id in ('a4', 'c6') and month is None and author_id is not None:
            projection = result.value if hasattr(result.value, 'get') else {}
            actors = projection.get('by_actor', {})
            value = actors.get(author_id) if hasattr(actors, 'get') else None
            if result.status in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.DEFERRED, MetricStatus.NOT_APPLICABLE) or value is None:
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE, numerator=None, denominator=None, evidence=(), scope=scope, details={}, warnings=result.warnings + ('No observed projection for this sender.',))
            else:
                note = 'Author projection includes spaces; excluding-whitespace count is unavailable.' if metric_id == 'a4' else 'ASR coverage refers to the whole chat; sender is not necessarily the speaker.'
                sliced[metric_id] = replace(result, value=value, numerator=None, denominator=None, evidence=(), scope=scope, details={}, warnings=result.warnings + (note,))
            continue
        if metric_id in ('c10', 'c16') and month is None and author_id is not None:
            projection = result.value if hasattr(result.value, 'get') else {}
            actors = projection.get('by_actor', {})
            entry = actors.get(author_id) if hasattr(actors, 'get') else None
            available = result.status not in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.DEFERRED, MetricStatus.NOT_APPLICABLE) and entry is not None
            if metric_id == 'c16' and available:
                available = hasattr(entry, 'get') and entry.get('voice_fraction') is not None and bool(entry.get('message_count'))
                value = entry.get('voice_fraction') if available else None
                numerator = entry.get('voice_message') if available else None
                denominator = entry.get('message_count') if available else None
                details = dict(entry) if available else {}
            else:
                value, numerator, denominator, details = entry, None, None, {}
            if not available:
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE, numerator=None, denominator=None, evidence=(), scope=scope, details={}, warnings=result.warnings + ('No observed projection for this sender.',))
            else:
                sliced[metric_id] = replace(result, value=value, numerator=numerator, denominator=denominator, evidence=(), scope=scope, details=details, warnings=result.warnings + ('Coverage refers to the whole chat.',))
            continue
        if metric_id in ('c3', 'c5') and month is None and author_id is not None:
            projection = result.value if hasattr(result.value, 'get') else {}
            actors = projection.get('by_actor', {})
            entry = actors.get(author_id) if hasattr(actors, 'get') else None
            details = {'speaker_identity': 'message sender; actual recorded speaker is not known'}
            available = (result.status not in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.DEFERRED, MetricStatus.NOT_APPLICABLE)
                         and hasattr(entry, 'get'))
            if metric_id == 'c3' and available:
                available = entry.get('voice_message') is not None and entry.get('audio') is not None
                value = {'voice_message': entry.get('voice_message'), 'audio': entry.get('audio')}
                numerator = denominator = None
            elif metric_id == 'c5' and available:
                value, numerator, denominator = entry.get('mean_seconds'), entry.get('seconds'), entry.get('known_duration_count')
                available = value is not None and numerator is not None and bool(denominator)
            else:
                value = numerator = denominator = None
                available = False
            if not available:
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                    numerator=None, denominator=None, evidence=(), scope=scope, details=details,
                    warnings=result.warnings + ('No observed projection for this sender.',))
            else:
                sliced[metric_id] = replace(result, value=value, numerator=numerator, denominator=denominator,
                    evidence=(), scope=scope, details=details,
                    warnings=result.warnings + ('Coverage and duration completeness refer to the whole chat.',))
            continue
        if metric_id in ('c1', 'c2') and month is None and author_id is not None:
            projection = result.details if metric_id == 'c1' else result.value
            durations = projection.get('by_actor_seconds', {}) if hasattr(projection, 'get') else {}
            seconds = durations.get(author_id) if hasattr(durations, 'get') and author_id != 'unknown' else None
            details = {'speaker_identity': 'message sender; actual recorded speaker is not known'}
            if (result.status in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.DEFERRED, MetricStatus.NOT_APPLICABLE)
                    or seconds is None):
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                    numerator=None, denominator=None, evidence=(), scope=scope, details=details,
                    warnings=result.warnings + ('No known audio duration for this sender, or identity is ambiguous.',))
            else:
                sliced[metric_id] = replace(result, value=seconds / 3600 if metric_id == 'c1' else seconds,
                    numerator=seconds if metric_id == 'c1' else None, denominator=None,
                    evidence=(), scope=scope, details=details,
                    warnings=result.warnings + ('Duration coverage is reported for the whole chat, not separately for this sender.',))
            continue
        if metric_id == 'a2' and month is None and author_id is not None:
            projection = result.value if isinstance(result.value, dict) else {}
            counts = projection.get('counts', {})
            proportions = projection.get('by_actor', {})
            value = proportions.get(author_id) if author_id != 'unknown' else None
            count = counts.get(author_id) if author_id != 'unknown' else None
            details = {'unknown_author_messages': projection.get('unknown')}
            if (result.status in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.DEFERRED)
                    or value is None or count is None or not result.denominator):
                sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                    numerator=None, evidence=(), scope=scope, details=details,
                    warnings=result.warnings + ('Author share is unavailable or identity is ambiguous.',))
            else:
                sliced[metric_id] = replace(result, value=value, numerator=count, evidence=(),
                    scope=scope, details=details)
            continue
        if metric_id == 'a1' and month is None and author_id is not None:
            data = result.details.get('by_actor', {})
            value = data.get(author_id)
        elif metric_id == 'a3' and month is None and author_id is not None:
            data = result.details.get('by_actor', {})
            value = data.get(author_id)
        elif metric_id == 'a1' and month is not None:
            source = results['b13']
            value_map = source.value if isinstance(source.value, dict) else {}
            data = value_map.get('by_month', {}) if author_id is None else value_map.get('by_actor_month', {}).get(author_id, {})
            value = data.get(month)
        else:
            sliced[metric_id] = replace(result, value=None, status=MetricStatus.NOT_APPLICABLE,
                numerator=None, denominator=None, evidence=(), scope=scope, details={},
                warnings=result.warnings + ('Slice is not implemented for this metric.',))
            continue
        if source.status in (MetricStatus.ERROR, MetricStatus.UNAVAILABLE, MetricStatus.DEFERRED):
            sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                numerator=None, denominator=None, evidence=(), scope=scope, details={},
                warnings=source.warnings + ('Source projection is unavailable.',))
        elif value is None:
            sliced[metric_id] = replace(result, value=None, status=MetricStatus.UNAVAILABLE,
                numerator=None, denominator=None, evidence=(), scope=scope, details={},
                warnings=source.warnings + ('No observed projection for this author or month; zero is not inferred.',))
        else:
            status = MetricStatus.PARTIAL if month is not None else source.status
            warnings = source.warnings + (('Monthly count excludes undated records.',) if month is not None else ())
            sliced[metric_id] = replace(result, value=value, status=status, numerator=None,
                denominator=None, evidence=(), scope=scope, details={}, warnings=warnings)
    return sliced
