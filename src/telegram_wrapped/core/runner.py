"""Execute analytics groups independently after successful normalization."""
from ..analytics.context import AnalysisContext
from ..analytics.models import AnalysisConfig, MetricResult, MetricStatus
from ..analytics import registry


def _group_for(metric_id):
    if metric_id[0] in 'abc':
        return 0
    if metric_id[0] == 'd':
        return 1
    if metric_id[0] in 'eh' or metric_id == 'i23':
        return 2
    return 3


def run_analysis(messages, config=None, *, lexical_options=None):
    context = AnalysisContext.from_messages(messages, config or AnalysisConfig())
    results = {}
    groups = (*registry._GROUPS, registry.compute_lexical)
    for index, calculate in enumerate(groups):
        failed = False
        try:
            group = calculate(context, lexical_options) if index == 3 else calculate(context)
            if not isinstance(group, dict):
                raise TypeError('invalid metric group')
            for metric_id, result in group.items():
                definition = registry.METRIC_DEFINITIONS.get(metric_id)
                if (definition is not None and _group_for(metric_id) == index
                        and metric_id not in results and isinstance(result, MetricResult)
                        and result.metric_id == metric_id):
                    results[metric_id] = result
        except Exception:
            failed = True
        for metric_id, definition in registry.METRIC_DEFINITIONS.items():
            if definition.level <= 2 and _group_for(metric_id) == index and metric_id not in results:
                warning = ('Calculator group failed.' if failed else 'Calculator group did not return this metric.')
                results[metric_id] = MetricResult(metric_id, None, 'unknown', MetricStatus.ERROR,
                    'core-group-error-1.0', scope={'level': definition.level},
                    coverage=context.coverage.dated_fraction, warnings=(warning,))
    for metric_id in registry.METRIC_DEFINITIONS:
        results.setdefault(metric_id, registry._unavailable(context, metric_id))
    return results
