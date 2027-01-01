"""Read-only composition of independent semantic revisions for presentation."""
from .semantic import DESCRIPTIONS, STAGE_IDS
import json
import math
from statistics import median

CALENDAR_LABELS = {
    'i2': 'theme', 'i3': 'conversation', 'i4': 'event',
    'i7': 'quote', 'i8': 'quote', 'i14': 'unusual',
    'i15': 'absurd', 'i16': 'warm', 'i24': 'quote',
}
CALENDAR_DEFINITIONS = {
    'i1': 'Главные темы переписки за год.',
    'i2': 'Кандидаты на главную тему каждого месяца.',
    'i3': 'Разговоры, выделенные в переписке как запоминающиеся.',
    'i4': 'События года с датами и подтверждениями из переписки.',
    'i7': 'Цитаты года со ссылками на их источники.',
    'i8': 'Кандидаты на цитату каждого месяца.',
    'i14': 'Необычные темы разговоров, предложенные по переписке.',
    'i15': 'Диалоги, выделенные за абсурдность или неожиданный поворот.',
    'i16': 'Тёплые сообщения и моменты поддержки или благодарности.',
    'i24': 'Цитаты для годовой подборки.',
    'i25': 'Творческое название фильма по мотивам переписки за год.',
    'f6': 'Повторяющиеся выражения, подтверждённые примерами из переписки.',
}


def benchmark_profiles(models, path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        records = data['results']
        result = {}
        for ident, profile in models.items():
            record = next((r for r in records if profile.get('sha256') and r.get('sha256') == profile['sha256']), None)
            if not record:
                continue
            def sample(key):
                values = [row[key] for row in record.get('rows', []) if isinstance(row.get(key), (int, float)) and math.isfinite(row[key]) and row[key] > 0]
                return median(values) if values else None
            result[ident] = {'prefill': sample('prompt_per_second'), 'decode': sample('predicted_per_second'),
                             'gpu_delta_mib': record.get('gpu_delta_mib'), 'suite': data.get('suite'),
                             'context': record.get('context'), 'max_tokens': record.get('max_tokens'),
                             'runtime_version': record.get('runtime_version'), 'gpu_layers': record.get('gpu_layers')}
        return result
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def overlay(run, revisions):
    result = {**run, 'metrics': dict(run.get('metrics', {}))}
    selected = {}
    provenance = {}
    selected_groups = set()
    projected_metrics = set()
    for revision in revisions:
        metrics = revision.get('metrics') or {}
        snapshot = revision.get('snapshot', {})
        is_calendar = snapshot.get('kind') == 'annual_calendar'
        for stage in snapshot.get('stages', []):
            group = (stage, is_calendar)
            if group in selected_groups or stage not in STAGE_IDS:
                continue
            available = {key: metrics[key] for key in STAGE_IDS[stage]
                         if key in metrics and metrics[key].get('status') in ('computed', 'partial')}
            if available:
                model = snapshot.get('assignments', {}).get(stage)
                profile = snapshot.get('profiles', {}).get(model, {})
                origin = {'revision_id': revision['id'], 'stage': stage, 'model': model, 'kind': snapshot.get('kind'),
                          'method_version': snapshot.get('versions', {}).get(stage),
                          'profile': {k: profile[k] for k in ('id', 'sha256', 'revision', 'quant', 'runtime_version', 'context', 'max_tokens') if k in profile}}
                result['metrics'].update({key: {**metric, 'semantic_provenance': origin,
                                               'semantic_description': DESCRIPTIONS.get(key, '')}
                                          for key, metric in available.items() if key not in projected_metrics})
                projected_metrics.update(available)
                selected_groups.add(group)
                selected.setdefault(stage, revision['id'])
                provenance.setdefault(stage, origin)
            elif is_calendar:
                selected_groups.add(group)
    result['semantic_revisions'] = selected
    result['semantic_provenance'] = provenance
    return result


def project_calendar(run, calendar):
    """Expose all saved calendar proposals, including themes without a reviewed pick."""
    if not calendar:
        return run
    from .annual_import import METHOD

    by_label = {}
    for month in calendar['months'].values():
        for collection in ('reviewed', 'all_candidates'):
            for item in month[collection]:
                for label in item.get('labels', []):
                    counts = by_label.setdefault(label, {'reviewed': 0, 'all_candidates': 0, 'has_usable': False})
                    counts[collection] += 1
                    if (item.get('owned') and item.get('anchor') and not item.get('errors')
                            and item.get('decision') != 'reject' and item.get('review_state') != 'change_requested'):
                        counts['has_usable'] = True

    metrics = dict(run['metrics'])
    for metric_id in set(CALENDAR_LABELS) | {'i1', 'i25', 'f6'}:
        if metric_id not in metrics:
            continue
        metric = dict(metrics[metric_id])
        label = CALENDAR_LABELS.get(metric_id)
        counts = by_label.get(label, {})
        reason = calendar.get('unprocessed_metrics', {}).get(metric_id)
        if counts:
            metric['definition'] = CALENDAR_DEFINITIONS[metric_id]
            metric['calendar_candidates'] = {
                'revision_id': calendar['revision_id'], 'label': label,
                'reviewed': counts['reviewed'], 'all_candidates': counts['all_candidates'],
            }
        if metric['status'] in ('deferred', 'unavailable') and counts.get('has_usable'):
            metric.update(status='partial', method_version=METHOD)
        elif metric['status'] in ('deferred', 'unavailable') and (reason or label):
            metric.update(status='unavailable', definition=CALENDAR_DEFINITIONS[metric_id],
                          calendar_reason=reason or 'В сохранённом анализе нет кандидатов для этого показателя.')
        metrics[metric_id] = metric
    return {**run, 'metrics': metrics}
