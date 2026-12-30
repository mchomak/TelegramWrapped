"""Read-only composition of independent semantic revisions for presentation."""
from .semantic import DESCRIPTIONS, STAGE_IDS
import json
import math
from statistics import median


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
    for revision in revisions:
        metrics = revision.get('metrics') or {}
        for stage in revision.get('snapshot', {}).get('stages', []):
            if stage in selected or stage not in STAGE_IDS:
                continue
            available = {key: metrics[key] for key in STAGE_IDS[stage]
                         if key in metrics and metrics[key].get('status') in ('computed', 'partial')}
            if available:
                snapshot = revision.get('snapshot', {})
                model = snapshot.get('assignments', {}).get(stage)
                profile = snapshot.get('profiles', {}).get(model, {})
                origin = {'revision_id': revision['id'], 'stage': stage, 'model': model,
                          'method_version': snapshot.get('versions', {}).get(stage),
                          'profile': {k: profile[k] for k in ('id', 'sha256', 'revision', 'quant', 'runtime_version', 'context', 'max_tokens') if k in profile}}
                result['metrics'].update({key: {**metric, 'semantic_provenance': origin,
                                               'semantic_description': DESCRIPTIONS.get(key, '')} for key, metric in available.items()})
                selected[stage] = revision['id']
                provenance[stage] = origin
    result['semantic_revisions'] = selected
    result['semantic_provenance'] = provenance
    return result
