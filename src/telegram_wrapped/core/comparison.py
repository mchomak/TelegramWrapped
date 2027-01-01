"""Private comparison features and immutable, compact comparison snapshots."""
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import html
import json
import math
import secrets
from statistics import median

from ..analytics.context import AnalysisContext
from ..analytics.lexical import LexicalOptions, tokenize
from ..analytics.media_reactions import _reaction_rows
from ..analytics.responses import analyze_responses
from .cache import plain_result

VERSION = 'comparison-1.1'
OBSERVED_VERSION = 'comparison-1.2'
IDS = ('e15', 'f4', *(f'j{i}' for i in range(1, 11)))
DEFAULT_RULES = {'min_responses': 20, 'min_count': 3, 'min_words': 500, 'min_reactions': 3, 'smoothing': 0.5}
COMPARISON_DEFINITIONS = {
    'j1': 'Место чата среди выбранных друзей по числу сообщений.',
    'j2': 'Место по суммарной известной длительности голосовых и аудио.',
    'j3': 'Место по числу дней, в которые в чате были сообщения.',
    'j4': 'Место по числу сообщений в ночные часы. Доля приведена от датированных сообщений.',
    'j5': 'Место по числу известных реакций в снимке выгрузки.',
    'j6': 'Место по числу отправок стикеров и GIF.',
    'j7': 'Место по медиане времени ответа владельца среди чатов с достаточным числом ответов.',
    'j8': 'Темы, выделенные в этом чате по общей для сравниваемых чатов таксономии.',
    'j9': 'Формы слов, которые владелец употреблял здесь чаще, чем в других выбранных чатах.',
    'j10': 'Показатели, по которым этот чат занял первое место.',
    'e15': 'Реакции, характерные для этого чата по сравнению с остальными выбранными чатами.',
    'f4': 'Слова, характерные для владельца в этом чате по сравнению с остальными выбранными чатами.',
}


def project_metrics(run, snapshot):
    """Put the saved cohort results on the matching chat's metric cards."""
    if not snapshot:
        return run
    metrics = dict(run['metrics'])
    for metric_id, metric in snapshot['metrics'].items():
        if metric_id not in IDS or metric_id not in metrics:
            continue
        row_index, row = next(((index, row) for index, row in enumerate(metric['rows'])
                               if row['run_id'] == run['run_id']), (None, None))
        base = metrics[metric_id]
        metrics[metric_id] = {
            **base,
            'status': row['status'] if row is not None else metric['status'],
            'value': row.get('value') if row is not None else None,
            'units': row.get('units', base.get('units')) if row is not None else base.get('units'),
            'method_version': snapshot['version'],
            'definition': COMPARISON_DEFINITIONS[metric_id],
            'comparison': {
                'id': snapshot['id'], 'scope': snapshot['scope'],
                'cohort_size': snapshot['cohort_size'],
                'row_index': row_index, 'row': row,
                'reason': (row or {}).get('reason') or metric.get('reason'),
                'min_count': snapshot['rules'].get('min_count'),
            },
        }
    return {**run, 'metrics': metrics}


def comparison_features(messages, config, lexical_options, metrics):
    """Build sensitive complete distributions once from normalized inputs."""
    options = lexical_options or LexicalOptions()
    context = AnalysisContext.from_messages(messages, config)
    words = Counter()
    word_evidence = {}
    for msg in context.messages:
        if msg.actor_id == config.owner_id:
            tokens = tokenize(msg.lexical_text(config.mode), options.normalize_yo)
            words.update(token.normalized for token in tokens)
            for token in tokens:
                word_evidence.setdefault(token.normalized, plain_result(msg.key))
    reactions, _, _, _, reaction_evidence, incomplete = _reaction_rows(context)
    response = analyze_responses(context.messages, config)
    selected = [item for item in response.selected if item.responding_actor_id == config.owner_id]
    seconds = [item.elapsed_seconds for item in selected]
    types = {m.chat_type for m in context.messages}
    asr_complete = config.mode == 'written' or not any(
        m.actor_id == config.owner_id and m.message_type in {'voice_message', 'audio', 'video_message'}
        and m.asr_status != 'completed' for m in context.messages)
    dated = [m.timestamp for m in context.messages if m.timestamp is not None]
    observed_bounds = {'start': dated[0].isoformat(), 'end': dated[-1].isoformat(),
                       'precision': 'timestamp'} if dated else None
    return {'schema_version': 1, 'chat_type': next(iter(types)) if len(types) == 1 else 'unknown',
            'coverage_complete': context.coverage.period_coverage_complete and not context.coverage.conflicted_keys and not context.coverage.undated_messages,
            'observed_bounds': observed_bounds,
            'owner_responses': {'median_seconds': median(seconds) if seconds else None, 'observations': len(seconds),
                                'evidence': [plain_result(item.target_key) for item in selected], 'partial': bool(response.warnings)},
            'gif_count': sum(m.message_type in {'gif', 'animation'} for m in context.messages),
            'distributions': {'words': {'counts': dict(words), 'total': sum(words.values()), 'complete': asr_complete,
                                        'stopwords': sorted(options.stopwords), 'evidence': word_evidence},
                              'reactions': {'counts': reactions, 'total': sum(reactions.values()), 'complete': not incomplete,
                                            'evidence': {key: plain_result(refs[0]) for key, refs in reaction_evidence.items() if refs}}}}


def _number(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _compatible(run):
    cfg = run.get('analysis_config') or {}
    dictionary = run.get('lexical_snapshot') or {}
    required = ('account_namespace', 'owner_id', 'timezone', 'period_start', 'period_end', 'mode')
    if any(not run.get(key) for key in required) or not dictionary.get('sha256') or any(key not in cfg for key in ('gap_seconds', 'long_gap_seconds')):
        return None
    return tuple(run[k] for k in required) + (cfg['gap_seconds'], cfg['long_gap_seconds'], dictionary['sha256'])


def _metric(run, key):
    metric = (run.get('metrics') or {}).get(key) or {}
    return metric if metric.get('status') in ('computed', 'partial') else {}


def _rank(rows, ascending=False):
    eligible = sorted((r for r in rows if _number(r.get('value'))), key=lambda r: ((r['value'] if ascending else -r['value']), r['run_id']))
    if len(eligible) < 2:
        for row in eligible:
            row['reason'] = 'insufficient_metric_cohort'
        return eligible + sorted((r for r in rows if not _number(r.get('value'))), key=lambda r: r['run_id'])
    prev = object()
    for index, row in enumerate(eligible, 1):
        if row['value'] != prev:
            rank = index
            prev = row['value']
        row['rank'] = rank
        row['percentile'] = (len(eligible) - rank) / (len(eligible) - 1) if len(eligible) > 1 else None
    return eligible + sorted((r for r in rows if not _number(r.get('value'))), key=lambda r: r['run_id'])


def _observed_coverage(run, features):
    coverage = run.get('effective_coverage') or {}
    bounds = features.get('observed_bounds')
    if not bounds:
        dates = (_metric(run, 'a10').get('details') or {}).get('dates')
        if isinstance(dates, list) and dates:
            bounds = {'start': dates[0], 'end': dates[-1], 'precision': 'date'}
    declaration = run.get('coverage_declaration') or {}
    return {
        'coverage_complete': features.get('coverage_complete'),
        'observed_bounds': bounds,
        'coverage': {key: coverage.get(key) for key in (
            'retained_messages', 'dated_messages', 'undated_messages', 'conflicted_keys',
            'outside_declared_coverage', 'period_coverage_complete',
        )},
        'coverage_declaration': {key: declaration.get(key) for key in ('start', 'end', 'complete')} if declaration else None,
    }


def _ranked_metric(rows, *, observed, ascending=False, partial=False):
    enough = sum(row['value'] is not None for row in rows) >= 2
    if observed:
        for row in rows:
            if row['value'] is not None:
                row['status'] = 'partial'
    status = 'unavailable' if not enough else (
        'partial' if partial or any(row['status'] != 'computed' for row in rows) else 'computed')
    return {
        'status': status, 'rows': _rank(rows, ascending),
        **({'reason': 'insufficient_metric_cohort'} if observed and not enough else {}),
    }


def compute_comparison(entries, rules=None, *, observed=False):
    """Compare selected saved runs without reading their source archives."""
    if type(observed) is not bool:
        raise ValueError('invalid_comparison_scope')
    rules = {**DEFAULT_RULES, **(rules or {})}
    if any(not _number(rules[k]) or rules[k] <= 0 for k in DEFAULT_RULES):
        raise ValueError('invalid_comparison_rules')
    snapshot = {'id': secrets.token_hex(16), 'version': OBSERVED_VERSION if observed else VERSION,
                'created_at': datetime.now(timezone.utc).isoformat(), 'scope': 'observed' if observed else 'strict',
                'rules': rules, 'cohort': [], 'exclusions': [], 'metrics': {}}
    selected = []
    semantic_by_run = {}
    baseline = None
    chats, ids, friends = set(), set(), set()
    for entry in entries:
        run, features = entry.get('run') or {}, entry.get('features') or {}
        rid, chat = run.get('run_id'), run.get('chat_id')
        label = {'title': run['title']} if isinstance(run.get('title'), str) and run['title'].strip() else {}
        signature = _compatible(run)
        participants = run.get('participants') or []
        known = {str(p['id']) for p in participants if isinstance(p, dict) and p.get('id')}
        counterpart = None
        if len(participants) == 2 and len(known) == 2 and run.get('owner_id') in known:
            counterpart = next(iter(known - {run['owner_id']}))
            if signature is not None:
                counterpart = f'{signature[0]}:{counterpart}'
        elif entry.get('friend_key_confirmed') is True and isinstance(entry.get('friend_key'), str) and entry['friend_key']:
            counterpart = entry['friend_key']
        reason = None
        if not rid or not chat or not signature: reason = 'missing_compatibility_metadata'
        elif rid in ids or chat in chats: reason = 'duplicate_chat_or_run'
        elif run.get('errors') or run.get('status') not in (None, 'completed'): reason = 'run_not_completed'
        elif not counterpart: reason = 'unconfirmed_counterpart'
        elif counterpart in friends: reason = 'duplicate_counterpart'
        elif features.get('schema_version') != 1: reason = 'missing_features'
        elif features.get('chat_type') != 'personal': reason = 'not_confirmed_personal_chat'
        elif not observed and not features.get('coverage_complete'): reason = 'incomplete_or_unknown_period_coverage'
        elif baseline is not None and signature != baseline: reason = 'incompatible_config'
        if reason:
            snapshot['exclusions'].append({'run_id': rid, 'reason': reason, **label})
            continue
        baseline = signature
        chats.add(chat); ids.add(rid); friends.add(counterpart)
        selected.append((run, features))
        semantic_by_run[rid] = entry.get('semantic_metrics')
        coverage = _observed_coverage(run, features) if observed else {'coverage_complete': True}
        snapshot['cohort'].append({'run_id': rid, 'chat_id': chat, **coverage, **label})
    snapshot['cohort_size'] = len(selected)
    snapshot['status'] = ('partial' if observed else 'computed') if len(selected) >= 2 else 'unavailable'
    if observed:
        snapshot['caveats'] = ['observed_records_only', 'raw_ranks_depend_on_observed_coverage']
        if any(item['coverage_complete'] is not True for item in snapshot['cohort']):
            snapshot['caveats'].append('incomplete_or_unknown_period_coverage')
    for mid in IDS:
        snapshot['metrics'][mid] = {'status': 'unavailable', 'rows': []}
        if observed and len(selected) < 2:
            snapshot['metrics'][mid]['reason'] = 'insufficient_metric_cohort'
    if not observed:
        snapshot['metrics']['j8']['status'] = 'deferred'
    if len(selected) < 2:
        return deepcopy(snapshot)
    # Saved semantic revisions are supplied explicitly by the caller; the base
    # quantitative run remains immutable and no archive/model is opened here.
    if observed:
        snapshot['metrics']['j8']['reason'] = 'missing_incomplete_or_incompatible_semantic_topics'
    if any(metrics is not None for metrics in semantic_by_run.values()):
        topic_metrics = [(run, (semantic_by_run.get(run['run_id']) or {}).get('i1') or {}) for run, _ in selected]
        signatures = {(m.get('method_version'), (m.get('details') or {}).get('taxonomy_version'),
                       (m.get('details') or {}).get('model_key')) for _, m in topic_metrics}
        valid = len(signatures) == 1 and all(signatures.pop())
        topic_evidence = {}
        if valid:
            valid = all(m.get('status') in ('computed', 'partial') and
                        (m.get('coverage') == 1.0 or (observed and _number(m.get('coverage')) and 0 < m['coverage'] < 1))
                        and isinstance((m.get('details') or {}).get('topic_distribution'), dict)
                        and bool(m['details']['topic_distribution'])
                        and all(isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v > 0
                                for k, v in m['details']['topic_distribution'].items()) for _, m in topic_metrics)
        if valid:
            for run, metric in topic_metrics:
                refs = {}
                items = metric['details'].get('items')
                if not isinstance(items, list):
                    valid = False
                    break
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get('evidence'), list):
                        valid = False
                        break
                    topic = item.get('topic')
                    if not isinstance(topic, str) or topic not in metric['details']['topic_distribution']:
                        valid = False
                        break
                    for ref in item['evidence']:
                        if (not isinstance(ref, dict) or ref.get('chat_id') != run['chat_id'] or
                            ref.get('message_id') is None or (observed and ref.get('account_id') != run['account_namespace'])):
                            valid = False
                            break
                        refs.setdefault(topic, {})[json.dumps(ref, sort_keys=True)] = ref
                if not valid or {k: len(v) for k, v in refs.items()} != metric['details']['topic_distribution']:
                    valid = False
                    break
                topic_evidence[run['run_id']] = refs
        if not valid:
            snapshot['metrics']['j8'] = {'status': 'unavailable', 'rows': [], 'reason': 'missing_incomplete_or_incompatible_semantic_topics'}
        else:
            rows = []
            for run, metric in topic_metrics:
                distribution = metric['details']['topic_distribution']
                other = {topic for other_run, other_metric in topic_metrics if other_run['run_id'] != run['run_id']
                         for topic in other_metric['details']['topic_distribution']}
                candidates = [{'topic': topic, 'message_count': count, 'not_observed_in_other_chats': True,
                               'evidence': list(topic_evidence[run['run_id']][topic].values())}
                              for topic, count in sorted(distribution.items()) if topic not in other]
                row = {'run_id': run['run_id'], 'status': 'partial', 'candidates': candidates}
                if observed:
                    row['coverage'] = metric['coverage']
                    if not candidates:
                        row['reason'] = 'no_distinct_topics'
                rows.append(row)
            snapshot['metrics']['j8'] = {'status': 'partial', 'rows': rows,
                'reason': 'model_extraction_candidates_not_proof_of_absence'}
    specs = {'j1': ('a1', None, 'messages'), 'j2': ('c1', 'seconds', 'seconds'),
             'j3': ('a10', None, 'days'), 'j4': ('b6', 'night_count', 'messages'),
             'j5': ('e2', 'snapshot_total', 'reactions'), 'j6': ('e11', 'count', 'sends')}
    for mid, (source, field, units) in specs.items():
        rows, versions = [], set()
        for run, feat in selected:
            m = _metric(run, source); v = m.get('value')
            if m: versions.add(m.get('method_version'))
            value = v.get(field) if field and isinstance(v, dict) else v if not field else None
            if mid == 'j2' and isinstance(v, dict) and v.get('duration_unknown_messages', 0):
                known = v.get('known_duration_messages')
                if not observed or not _number(known) or known <= 0:
                    value = None
            if observed and mid == 'j3' and (m.get('details') or {}).get('dates') == []:
                value = None
            if mid == 'j4' and isinstance(v, dict) and not v.get('dated_count'): value = None
            if mid == 'j6': value = value + feat['gif_count'] if _number(value) and _number(feat.get('gif_count')) else None
            known_reactions_only = False
            if observed and mid == 'j5' and isinstance(v, dict) and value is None:
                known_total = v.get('snapshot_known_total')
                if _number(known_total) and known_total > 0:
                    value = known_total
                    known_reactions_only = True
            row = {'run_id': run['run_id'], 'value': value if _number(value) else None, 'rank': None,
                   'status': m.get('status', 'unavailable'), 'denominator': m.get('denominator'),
                   'units': units, 'coverage': m.get('coverage'), 'evidence': m.get('evidence', [])}
            if observed and mid == 'j2' and isinstance(v, dict):
                row['denominator'] = v.get('known_duration_messages', row['denominator'])
                row['unknown_duration_messages'] = v.get('duration_unknown_messages')
            if mid == 'j4' and isinstance(v, dict):
                row['denominator'] = v.get('dated_count')
                row['fraction'] = (
                    value / row['denominator'] if _number(value) and _number(row['denominator'])
                    and row['denominator'] > 0 else None
                ) if observed else v.get('fraction')
            if mid == 'j5':
                messages = _metric(run, 'a1').get('value')
                row['per_1000_messages'] = value * 1000 / messages if _number(value) and _number(messages) and messages > 0 else None
                row['rate_denominator'] = messages if _number(messages) and messages > 0 else None
                if observed:
                    row['known_reactions_only'] = known_reactions_only
                    row['missing_snapshot_count_rows'] = v.get('missing_snapshot_count_rows') if isinstance(v, dict) else None
            if row['value'] is None: row['status'] = 'unavailable'; row['reason'] = 'missing_value_or_denominator'
            rows.append(row)
        if len(versions) > 1 or None in versions:
            for row in rows:
                row.update(value=None, status='unavailable', reason='incompatible_metric_version')
                if observed:
                    for field in ('fraction', 'per_1000_messages'):
                        if field in row:
                            row[field] = None
        snapshot['metrics'][mid] = _ranked_metric(rows, observed=observed, partial=mid == 'j6')
    rows = []
    response_metrics = {run['run_id']: _metric(run, 'd3') for run, _ in selected}
    response_versions = {metric.get('method_version') for metric in response_metrics.values() if metric}
    compatible_versions = len(response_versions) == 1 and None not in response_versions
    for run, feat in selected:
        response = feat.get('owner_responses') or {}; n = response.get('observations'); val = response.get('median_seconds')
        has_method = bool(response_metrics[run['run_id']])
        ok = _number(n) and n >= rules['min_responses'] and _number(val) and compatible_versions and has_method
        rows.append({'run_id': run['run_id'], 'value': val if ok else None, 'rank': None, 'denominator': n, 'units': 'seconds',
                     'status': ('partial' if response.get('partial') else 'computed') if ok else 'unavailable',
                     'reason': None if ok else ('incompatible_metric_version' if not compatible_versions or not has_method else 'insufficient_responses'), 'evidence': response.get('evidence', [])})
    snapshot['metrics']['j7'] = _ranked_metric(rows, observed=observed, ascending=True)
    for mid, dist_name, minimum in (('e15','reactions','min_reactions'), ('f4','words','min_words'), ('j9','words','min_words')):
        distributions = [(run, (feat.get('distributions') or {}).get(dist_name)) for run, feat in selected]
        methods = {_metric(run, 'e1' if dist_name == 'reactions' else 'f1').get('method_version') for run, _ in selected}
        if len(methods) != 1 or None in methods or any(not isinstance(d, dict) or (not observed and not d.get('complete')) or not isinstance(d.get('counts'), dict) or any(not isinstance(k, str) or not isinstance(v, int) or isinstance(v, bool) or v < 0 for k, v in d['counts'].items()) or not _number(d.get('total')) or d['total'] < rules[minimum] or sum(d['counts'].values()) != d['total'] for _, d in distributions):
            snapshot['metrics'][mid]['reason'] = 'missing_incomplete_or_small_distribution'
            continue
        rows = []
        for run, d in distributions:
            others = [other for other_run, other in distributions if other_run['run_id'] != run['run_id']]
            other_total = sum(other['total'] for other in others)
            candidates = []
            for term, count in d['counts'].items():
                if count < rules['min_count'] or (dist_name == 'words' and term in d.get('stopwords', [])): continue
                other_count = sum(other['counts'].get(term, 0) for other in others)
                rate, other_rate = count / d['total'], other_count / other_total
                score = (rate + rules['smoothing'] / d['total']) / (other_rate + rules['smoothing'] / other_total)
                candidate = {'term': term, 'count': count, 'denominator': d['total'], 'per_1000': rate * 1000,
                             'other_count': other_count, 'other_denominator': other_total, 'other_per_1000': other_rate * 1000,
                             'ratio': score, 'evidence': (d.get('evidence') or {}).get(term)}
                candidate['not_observed_in_other_chats' if observed else 'unique_in_cohort'] = other_count == 0
                candidates.append(candidate)
            candidates.sort(key=lambda item: (-item['ratio'], item['term']))
            row = {'run_id': run['run_id'], 'status': 'partial' if observed or mid == 'j9' else 'computed',
                   'candidates': candidates[:20]}
            if observed:
                row['distribution_complete'] = d.get('complete')
                row['denominator'] = d['total']
                row['other_denominator'] = other_total
                if not candidates:
                    row.update(status='unavailable', reason='no_candidates_meeting_thresholds')
            rows.append(row)
        status = 'partial' if observed or mid == 'j9' else 'computed'
        snapshot['metrics'][mid] = {'status': status, 'rows': rows}
        if observed and not any(row['candidates'] for row in rows):
            snapshot['metrics'][mid].update(status='unavailable', reason='no_candidates_meeting_thresholds')
    records = []
    for run, _ in selected:
        candidates = []
        for mid in ('j1','j2','j3','j4','j5','j6','j7'):
            for row in snapshot['metrics'][mid]['rows']:
                if row['run_id'] == run['run_id'] and row.get('rank') == 1 and row.get('percentile') is not None:
                    candidates.append({'metric_id': mid, **row})
        records.append({'run_id': run['run_id'], 'candidates': candidates, 'status': 'partial' if candidates else 'unavailable'})
    snapshot['metrics']['j10'] = {'status': 'partial' if any(r['candidates'] for r in records) else 'unavailable', 'rows': records}
    if observed and snapshot['metrics']['j10']['status'] == 'unavailable':
        snapshot['metrics']['j10']['reason'] = 'no_ranked_records'
    return deepcopy(snapshot)


def comparison_html(snapshot):
    """Standalone escaped view of exactly the stored snapshot."""
    body = html.escape(json.dumps(snapshot, ensure_ascii=False, indent=2, allow_nan=False))
    topics = (snapshot.get('metrics', {}).get('j8') or {}).get('rows', [])
    rows = []
    for row in topics:
        for candidate in row.get('candidates', []):
            cells = [row.get('run_id'), candidate.get('topic'), candidate.get('message_count')]
            rows.append('<tr>' + ''.join('<td>' + html.escape(str(value if value is not None else '—')) + '</td>' for value in cells) + '</tr>')
    table = ('<h2>j8: темы, не обнаруженные в других чатах</h2><table><thead><tr><th>Расчёт</th><th>Тема</th><th>Сообщений</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table>') if rows else ''
    return '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Сравнение</title><body><h1>Сравнение</h1>' + table + '<pre>' + body + '</pre></body></html>'
