"""Bounded local semantic pilot. Private results stay under data_local/semantic."""
import json
import math
import random
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from telegram_wrapped.analytics.models import AnalysisConfig
from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.core import semantic
from telegram_wrapped.core.sources import inspect_source, load_messages
from telegram_wrapped.core.semantic import STAGES, STAGE_IDS, prepare, validate, aggregate
from telegram_wrapped.core.semantic_runtime import Runtime, load_profiles


def eligible(messages, config, now=None):
    now = now or datetime.now(timezone.utc)
    return [m for m in AnalysisContext.from_messages(messages, config).dated_messages
            if m.timestamp <= now]



def inventory_chat(messages, config, count, sample_size=None, now=None):
    rows = eligible(messages, config, now)
    if sample_size is not None and sample_size < 2:
        raise ValueError('invalid_sample_size')
    n = len(rows)
    sample = rows if sample_size is None else random.Random(20261230).sample(rows, min(n, sample_size))
    def tokens(mode):
        values = [count(m.lexical_text(mode)) if m.lexical_text(mode) else 0 for m in sample]
        mean = statistics.mean(values) if values else 0
        error = (n * statistics.stdev(values) / math.sqrt(len(values)) *
                 math.sqrt((n - len(values)) / (n - 1)) if 1 < len(values) < n else 0)
        return {'estimate': round(n * mean), 'sample_size': len(values),
                'standard_error': round(error, 2), 'method': 'full' if len(sample) == n else 'simple_random_without_replacement_seed_20261230'}
    lengths = sorted(len(m.lexical_text('combined')) for m in rows)
    def percentile(p):
        return lengths[round((len(lengths) - 1) * p)] if lengths else 0
    return {'messages': n, 'written_messages': sum(bool(m.lexical_text('written')) for m in rows),
            'spoken_messages': sum(bool(m.lexical_text('spoken')) for m in rows),
            'eligible_messages': sum(bool(m.lexical_text(config.mode)) for m in rows),
            'asr_completed': sum(m.asr_status == 'completed' for m in rows),
            'asr_other_or_missing': sum(m.asr_status != 'completed' for m in rows),
            'length_chars_p50': percentile(.5), 'length_chars_p90': percentile(.9),
            'length_chars_max': max(lengths, default=0),
            'written_tokens': tokens('written'), 'spoken_tokens': tokens('spoken')}


VALIDATION_CODES = frozenset(('invalid_semantic_output', 'invalid_semantic_item',
    'invalid_semantic_evidence', 'invalid_semantic_field', 'invalid_semantic_enum',
    'missing_quote', 'missing_topic', 'ungrounded_cancellation', 'conflicting_event_status',
    'invalid_event_date', 'quote_not_in_source'))

def error_code(exc):
    if isinstance(exc, TimeoutError):
        return 'TIMEOUT'
    if isinstance(exc, ValueError):
        code = str(exc)
        return code.upper() if code in VALIDATION_CODES else 'INVALID_RESPONSE'
    return 'RUNTIME_ERROR'


def run_pilot(messages, config, profiles, runtime, sample_size=128, max_units=None, max_attempts=2):
    rows = [m for m in eligible(messages, config) if m.lexical_text(config.mode)]
    # A deterministic contiguous middle window preserves local chronology and reply context.
    start = max(0, (len(rows) - sample_size) // 2)
    sample = rows[start:start + sample_size]
    completed, totals, stats = [], {}, {}
    wall_start = time.perf_counter()
    for stage in STAGES:
        profile = profiles[stage]
        stage_start = time.perf_counter()
        try:
            units = prepare(sample, config, stage, profile, lambda text: runtime.count(profile, text))
            totals[stage] = len(units)
            preparation_seconds = time.perf_counter() - stage_start
            results = []
            for unit in units[:max_units]:
                call_start = time.perf_counter()
                errors, attempts, input_tokens, output_tokens = [], 0, 0, 0
                for attempt in range(max_attempts):
                    attempts += 1
                    try:
                        result = runtime(profile, semantic.retry_prompt(unit, attempt), unit['schema'])
                        input_tokens += result['input_tokens']
                        output_tokens += result['output_tokens']
                        validated = validate(unit, result['data'])
                        completed.append((unit, validated))
                        break
                    except Exception as exc:
                        errors.append(error_code(exc))
                results.append({'status': 'completed' if len(errors) < attempts else 'failed',
                                'attempts': attempts, 'error_codes': errors,
                                'input_tokens': input_tokens, 'output_tokens': output_tokens,
                                'elapsed_seconds': time.perf_counter() - call_start})
            stats[stage] = {'status': ('no_units' if not results else 'completed' if all(r['status'] == 'completed' for r in results) else 'partial'),
                            'sample_units': len(units), 'attempted_units': len(results), 'calls': results,
                            'preparation_seconds': preparation_seconds,
                            'elapsed_seconds': time.perf_counter() - stage_start}
        except Exception:
            totals[stage] = 0
            stats[stage] = {'status': 'failed', 'sample_units': None, 'attempted_units': 0,
                            'calls': [], 'elapsed_seconds': time.perf_counter() - stage_start}
    aggregation_start = time.perf_counter()
    metrics = aggregate(sample, config, completed, totals)
    aggregation_seconds = time.perf_counter() - aggregation_start
    return {'sample_eligible_messages': len(sample), 'stages': stats, 'metrics': metrics,
            'elapsed_seconds': time.perf_counter() - wall_start, 'aggregation_seconds': aggregation_seconds}


def forecast(inventory, pilot):
    sample = pilot['sample_eligible_messages']
    output = {}
    for stage, stat in pilot['stages'].items():
        successes = [c for c in stat['calls'] if c['status'] == 'completed']
        if not sample or not successes or stat['sample_units'] is None:
            output[stage] = {'status': 'unavailable'}
            continue
        units = inventory.get('measured_stages', {}).get(stage, {}).get('units', inventory['eligible_messages'] * stat['sample_units'] / sample)
        attempted = max(1, stat['attempted_units'])
        preparation_per_unit = stat.get('preparation_seconds', 0) / max(1, stat['sample_units'])
        call_per_unit = sum(c['elapsed_seconds'] for c in stat['calls']) / attempted
        measured = inventory.get('measured_stages', {}).get(stage)
        seconds = (measured['preparation_seconds'] if measured else units * preparation_per_unit) + units * call_per_unit + pilot.get('aggregation_seconds', 0) * inventory['eligible_messages'] / sample / len(STAGES)
        output[stage] = {'status': 'estimated', 'units': round(units),
                         'input_tokens': round(units * statistics.mean(c['input_tokens'] for c in stat['calls'])),
                         'output_tokens': round(units * statistics.mean(c['output_tokens'] for c in stat['calls'])),
                         'seconds': round(seconds),
                         'estimated_attempts': round(units * statistics.mean(c['attempts'] for c in stat['calls'])),
                         'limitation': 'single_contiguous_window_no_statistical_interval; failed_call_tokens_unknown'}
    return output


def main():
    # Fixed source and output paths prevent accidentally exposing arbitrary files.
    wall_start = time.perf_counter()
    registry = load_profiles()
    profiles = {stage: registry['models'][registry.get('overrides', {}).get(stage) or registry['default']] for stage in STAGES}
    paths = sorted((ROOT / 'output' / 'enriched').glob('**/result.with-transcripts.json'))
    if not paths:
        raise ValueError('no_sources')
    config = AnalysisConfig()
    runtime = Runtime()
    chats = []
    try:
        for path in paths:
            source = inspect_source(path)
            for chat in source['chats']:
                messages = load_messages(path, chat['id'])
                chats.append({'source': str(path), 'chat_id': chat['id'], 'messages': messages})
        # Duplicate identities across files are ambiguous without an explicit manifest.
        identities = [row['chat_id'] for row in chats]
        if len(identities) != len(set(identities)):
            raise ValueError('duplicate_chat')
        inventories = []
        for chat in chats:
            inventories.append(inventory_chat(chat['messages'], config, lambda text: runtime.count(profiles['themes'], text)))
        # One bounded chat, chosen deterministically without displaying identity.
        selected = max(range(len(chats)), key=lambda i: inventories[i]['eligible_messages'])
        measured = run_pilot(chats[selected]['messages'], config, profiles, runtime)
        for stage in STAGES:
            for chat, inv in zip(chats, inventories):
                started = time.perf_counter()
                units = prepare(chat['messages'], config, stage, profiles[stage], lambda text: runtime.count(profiles[stage], text))
                inv.setdefault('measured_stages', {})[stage] = {'units': len(units), 'preparation_seconds': time.perf_counter() - started}
        result = {'version': 2, 'inventory_model': profiles['themes']['id'],
                  'pilot_chat_index': selected, 'pilot': measured,
                  'chats': [{'source': chat['source'], 'chat_id': chat['chat_id'], 'inventory': inv,
                             'forecast': forecast(inv, measured)} for chat, inv in zip(chats, inventories)]}
        result['elapsed_before_write_seconds'] = time.perf_counter() - wall_start
        target = ROOT / 'data_local' / 'semantic' / ('pilot-' + uuid.uuid4().hex + '.json')
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8') as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        forecasts = [forecast(inv, measured) for inv in inventories]
        summary = {'messages': sum(i['messages'] for i in inventories),
                   'written_messages': sum(i['written_messages'] for i in inventories),
                   'spoken_messages': sum(i['spoken_messages'] for i in inventories),
                   'asr_completed': sum(i['asr_completed'] for i in inventories),
                   'asr_other_or_missing': sum(i['asr_other_or_missing'] for i in inventories),
                   'written_tokens': sum(i['written_tokens']['estimate'] for i in inventories),
                   'spoken_tokens': sum(i['spoken_tokens']['estimate'] for i in inventories),
                   'pilot_seconds': measured['elapsed_seconds'],
                   'stages': {k: {'status': v['status'], 'units': v['sample_units'],
                                  'attempts': sum(c['attempts'] for c in v['calls']),
                                  'errors': {code: sum(c['error_codes'].count(code) for c in v['calls'])
                                             for code in sorted({*map(str.upper, VALIDATION_CODES), 'INVALID_RESPONSE', 'TIMEOUT', 'RUNTIME_ERROR'})},
                                  'forecast_seconds': (sum(f[k]['seconds'] for f in forecasts) if all(f[k]['status'] == 'estimated' for f in forecasts) else None),
                                  'forecast_units': (sum(f[k]['units'] for f in forecasts) if all(f[k]['status'] == 'estimated' for f in forecasts) else None),
                                  'forecast_input_tokens': (sum(f[k]['input_tokens'] for f in forecasts) if all(f[k]['status'] == 'estimated' for f in forecasts) else None),
                                  'forecast_output_tokens': (sum(f[k]['output_tokens'] for f in forecasts) if all(f[k]['status'] == 'estimated' for f in forecasts) else None)}
                              for k, v in measured['stages'].items()},
                   'metrics': {k: {'status': v['status'], 'coverage': v['coverage']}
                               for k, v in measured['metrics'].items()}}
        print(json.dumps(summary, ensure_ascii=True))
        print('PILOT_COMPLETED' if all(s['status'] == 'completed' for s in measured['stages'].values()) else 'PILOT_PARTIAL')
    finally:
        runtime.close()


def supplemental():
    report = max((ROOT / 'data_local' / 'semantic').glob('pilot-*.json'), key=lambda p: p.stat().st_mtime_ns)
    previous = json.loads(report.read_text(encoding='utf-8'))
    registry = load_profiles()
    profiles = {stage: registry['models'][registry.get('overrides', {}).get(stage) or registry['default']] for stage in STAGES}
    selected = previous['chats'][previous['pilot_chat_index']]
    if Path(selected['source']).stat().st_mtime_ns > report.stat().st_mtime_ns:
        raise ValueError('source_changed')
    messages = load_messages(selected['source'], selected['chat_id'])
    config = AnalysisConfig()
    if len([m for m in eligible(messages, config) if m.lexical_text(config.mode)]) != selected['inventory']['eligible_messages']:
        raise ValueError('source_changed')
    runtime = Runtime()
    start = time.perf_counter()
    try:
        result = run_pilot(messages, config, profiles, runtime, max_attempts=3)
        estimates = [forecast(c['inventory'], result) for c in previous['chats']]
        ranges = {}
        for stage in STAGES:
            calls = result['stages'][stage]['calls']
            if not calls:
                ranges[stage] = None
                continue
            times = [c['elapsed_seconds'] for c in calls]
            units = sum(c['inventory']['measured_stages'][stage]['units'] for c in previous['chats'])
            prep = sum(c['inventory']['measured_stages'][stage]['preparation_seconds'] for c in previous['chats'])
            ranges[stage] = {'low_seconds': round(prep + units * min(times)),
                             'high_seconds': round(prep + units * max(times)),
                             'estimate_seconds': sum(e[stage]['seconds'] for e in estimates),
                             'measured_units_previous_version': units,
                             'input_tokens': sum(e[stage]['input_tokens'] for e in estimates),
                             'output_tokens': sum(e[stage]['output_tokens'] for e in estimates),
                             'attempts': sum(e[stage]['estimated_attempts'] for e in estimates)}
        private = {'pilot': result, 'forecast_ranges': ranges, 'chat_forecasts': estimates, 'prior_inventory_reused': True,
                   'elapsed_before_write_seconds': time.perf_counter() - start}
        target = ROOT / 'data_local' / 'semantic' / ('supplement-' + uuid.uuid4().hex + '.json')
        with target.open('x', encoding='utf-8') as handle:
            json.dump(private, handle, ensure_ascii=False, indent=2)
        summary = {'elapsed_seconds': private['elapsed_before_write_seconds'], 'ranges': ranges,
                   'stages': {stage: {'status': data['status'], 'units': data['sample_units'],
                              'attempts': sum(c['attempts'] for c in data['calls']),
                              'errors': {code: sum(c['error_codes'].count(code) for c in data['calls'])
                                         for code in sorted({*map(str.upper, VALIDATION_CODES), 'INVALID_RESPONSE', 'TIMEOUT', 'RUNTIME_ERROR'})}}
                              for stage, data in result['stages'].items()},
                   'metrics': {k: {'status': v['status'], 'coverage': v['coverage']} for k, v in result['metrics'].items()}}
        print(json.dumps(summary, ensure_ascii=True))
        print('PILOT_COMPLETED' if all(s['status'] == 'completed' for s in result['stages'].values()) else 'PILOT_PARTIAL')
    finally:
        runtime.close()


if __name__ == '__main__':
    try:
        supplemental() if sys.argv[1:] == ['--supplement'] else main()
    except Exception:
        print('PILOT_FAILED')
        sys.exit(1)
