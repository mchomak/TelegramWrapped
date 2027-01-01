"""Import stored annual calendar analyses into completed PostgreSQL runs."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ..analytics.models import Message, MetricResult, MetricStatus
from .cache import plain_result

SCHEMA = 'telegram-wrapped-calendar-pilot-v1'
METHOD = 'annual-deepseek-calendar-1'
MONTH = re.compile(r'[0-9]{4}-(0[1-9]|1[0-2])')
LABELS = {'theme', 'conversation', 'event', 'quote', 'warm', 'absurd', 'unusual'}
REVIEWED = 'telegram-wrapped-calendar-reviewed-v1'
REVIEW_NOTES = 'telegram-wrapped-calendar-review-v1'
ARTIFACT_EXTENSIONS = {'.json', '.jsonl', '.md', '.tsv', '.html', '.log'}
NONMETRICS = {
    'f6': 'Пакет не содержит расчёта повторяющихся выражений.',
    'i1': 'Пакет не содержит годового обобщения тем по общей таксономии.',
    'i25': 'Пакет не содержит названия фильма по итогам года.',
    'j8': 'Кандидаты используют свободные названия тем. Общая таксономия для сравнения отсутствует.',
}


class ImportError(ValueError):
    """Validation failure with a safe machine-readable code."""


def require(condition, code='invalid_bundle'):
    if not condition:
        raise ImportError(code)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def timestamp(value):
    require(isinstance(value, str))
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        raise ImportError('invalid_timestamp') from None
    require(instant.utcoffset() is not None, 'invalid_timestamp')
    return instant


def stable_id(value):
    require(type(value) in (int, str) and str(value) != '', 'invalid_message_identity')
    return str(value)


def object_json(body):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), 'duplicate_json_key')
        return result

    parsed = json.loads(body, object_pairs_hook=unique)
    require(isinstance(parsed, dict))
    return parsed


@dataclass(frozen=True)
class Bundle:
    artifacts: dict[str, bytes]
    fingerprint: str
    plan: dict
    source_map: dict
    results: dict
    review: dict | None

    @property
    def source_sha256(self):
        return self.plan['source_sha256']

    @property
    def period(self):
        return timestamp(self.plan['start']), timestamp(self.plan['end_exclusive'])


def load_bundle(root: Path) -> Bundle:
    require(root.is_dir() and not root.is_symlink(), 'bundle_missing')
    artifacts = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if any(part.startswith('.') or part == '__pycache__' for part in relative.parts):
            continue
        require(not path.is_symlink(), 'bundle_symlink')
        if path.is_file() and path.suffix.lower() in ARTIFACT_EXTENSIONS:
            artifacts[relative.as_posix()] = path.read_bytes()

    require({'PLAN.json', 'source_map.json', 'RESULTS.json'} <= artifacts.keys(), 'bundle_missing')
    plan, source_map, results = (object_json(artifacts[name]) for name in ('PLAN.json', 'source_map.json', 'RESULTS.json'))
    names = [name for name in ('REVIEWED.json', 'REVIEW_NOTES.json') if name in artifacts]
    require(len(names) <= 1, 'ambiguous_review')
    review = object_json(artifacts[names[0]]) if names else None
    if review is not None:
        require(review.get('schema') == (REVIEWED if names[0] == 'REVIEWED.json' else REVIEW_NOTES)
                and review.get('base') == 'RESULTS.json', 'invalid_review')
    require(plan.get('schema') == results.get('schema') == SCHEMA
            and results.get('manifest') == 'PLAN.json' and results.get('source_map') == 'source_map.json')
    require(isinstance(plan.get('source_sha256'), str) and re.fullmatch('[a-f0-9]{64}', plan['source_sha256']),
            'invalid_source_digest')
    artifact_manifest = {name: digest(body) for name, body in artifacts.items()}
    bundle = Bundle(artifacts, digest(json.dumps(artifact_manifest, sort_keys=True).encode()),
                    plan, source_map, results, review)
    start, end = bundle.period
    zone = ZoneInfo(plan['timezone'])
    local_start, local_end = start.astimezone(zone), end.astimezone(zone)
    require(local_start.strftime('%m-%d %H:%M:%S.%f') == local_end.strftime('%m-%d %H:%M:%S.%f')
            == '01-01 00:00:00.000000' and local_end.year == local_start.year + 1, 'invalid_annual_period')
    require(set(results['months']) == {f'{local_start.year}-{month:02}' for month in range(1, 13)})
    for month in results['months'].values():
        for attempt in month['attempts']:
            path = Path(attempt['file'])
            require(path.parent == Path('runs') and path.suffix == '.json' and path.as_posix() in artifacts,
                    'missing_raw_attempt')
    return bundle


def validate_scope(bundle: Bundle, scope: dict):
    require(scope['status'] == 'completed', 'run_not_completed')
    payload, source = scope['payload'], scope['source']
    require(scope['chat_id'] == scope['source_chat_id'] == str(payload['chat_id'])
            and scope['account_namespace'] == payload['account_namespace'], 'run_scope_mismatch')
    require(payload.get('mode') == 'combined' and payload.get('timezone') == bundle.plan['timezone']
            and (scope['period_start'], scope['period_end']) == bundle.period, 'run_period_mismatch')
    digest_pair = payload['source'].get('paired_sha256')
    effective_digest = digest_pair or payload['source']['sha256']
    manifest = source['manifest']['sources']
    require(effective_digest == bundle.source_sha256
            and any(entry['sha256'] == effective_digest and entry['role'] == 'enriched' for entry in manifest)
            and payload['source_manifest']['sources'] == manifest, 'source_digest_mismatch')


def resolve_source_map(bundle: Bundle, messages: list[Message], chat_id: str, account_namespace: str):
    start, end = bundle.period
    eligible = {}
    for message in messages:
        if message.service or message.timestamp is None or not start <= message.timestamp < end:
            continue
        require(message.key.chat_id == chat_id and message.key.account_id == account_namespace
                and bundle.source_sha256 in message.source_refs, 'message_scope_mismatch')
        ident = stable_id(message.key.message_id)
        require(ident not in eligible, 'duplicate_message_identity')
        eligible[ident] = message

    resolved = {}
    seen = set()
    for ident, entry in bundle.source_map.items():
        require(re.fullmatch('[1-9][0-9]*', ident) and isinstance(entry, dict), 'invalid_source_map')
        telegram_id = stable_id(entry['message_id'])
        message = eligible.get(telegram_id)
        require(stable_id(entry['chat_id']) == chat_id and message is not None and telegram_id not in seen,
                'source_map_scope_mismatch')
        require(timestamp(entry['sent_at']) == message.timestamp, 'source_map_timestamp_mismatch')
        resolved[int(ident)] = message
        seen.add(telegram_id)
    require(len(resolved) == bundle.plan['message_count'] == len(eligible), 'source_map_coverage_mismatch')
    return resolved


def _ref(message):
    return plain_result(message.key) if message is not None else None


def _dedupe(refs):
    return list({(ref['account_id'], ref['chat_id'], str(ref['message_id'])): ref for ref in refs}.values())


def _candidate(entry, candidate_id, messages, zone, *, decision, origin, reason=None, extras=()):
    raw_item = entry.get('item')
    item = raw_item if isinstance(raw_item, dict) else {}
    errors = list(entry.get('errors', ()))
    if not isinstance(raw_item, dict):
        errors.append('item_format')
    labels = list(dict.fromkeys(label for label in (entry.get('labels') or item.get('labels') or [])
                                if isinstance(label, str) and label in LABELS))
    anchor_id = item.get('anchor')
    anchor = messages.get(anchor_id) if type(anchor_id) is int else None
    if anchor is None:
        errors.append('anchor_unmapped')
    raw_evidence = item.get('evidence')
    evidence = [_ref(messages[ident]) for ident in [*(raw_evidence if isinstance(raw_evidence, list) else []), *extras]
                if type(ident) is int and ident in messages]
    if not isinstance(raw_evidence, list) or not raw_evidence or any(type(ident) is not int or ident not in messages
                                                                    for ident in raw_evidence):
        errors.append('evidence_unmapped')
    raw_quote = item.get('quote')
    quote = None
    if isinstance(raw_quote, dict):
        ident, field, snippet = (raw_quote.get(key) for key in ('id', 'field', 'text'))
        message = messages.get(ident) if type(ident) is int else None
        corpus = {'w': 'written', 's': 'spoken'}.get(field) if isinstance(field, str) else None
        verified = bool(message and corpus and isinstance(snippet, str) and snippet.strip()
                        and snippet in message.lexical_text(corpus))
        quote = {'message_key': _ref(message), 'field': field, 'corpus': corpus,
                 'text': snippet, 'verified': verified}
        if not verified:
            errors.append('quote_unverified_in_source')
        if verified:
            evidence.append(_ref(message))
    elif raw_quote is not None or {'quote', 'warm'}.intersection(labels):
        errors.append('quote_missing')
    when = anchor.timestamp.astimezone(zone).isoformat() if anchor is not None else None
    return {'candidate_id': candidate_id, 'labels': labels,
            'title': item.get('title') if isinstance(item.get('title'), str) else None,
            'description': item.get('description') if isinstance(item.get('description'), str) else None,
            'anchor': _ref(anchor), 'anchor_date': when, 'evidence': _dedupe(evidence), 'quote': quote,
            'decision': decision, 'reason': reason, 'errors': list(dict.fromkeys(errors)), 'origin': origin,
            'owned': bool(entry.get('owned', True)), 'attempt': entry.get('from')}


def _review_rows(bundle, months, originals, messages, zone):
    review = bundle.review or {}
    by_id = {}
    edits = []
    for note in review.get('notes', []):
        ident, decision = note['candidate_id'], note['decision']
        require(ident not in by_id and (ident in originals or decision == 'add'), 'invalid_review_candidate')
        require(decision in {'keep', 'edit', 'split', 'reject', 'drop', 'add'}, 'invalid_review_decision')
        extras = note.get('extra_evidence', [])
        require(all(type(index) is int and index in messages for index in extras), 'invalid_review_evidence')
        normalized = {'candidate_id': ident, 'decision': decision, 'reason': note.get('reason'),
                      'extra_evidence': [_ref(messages[index]) for index in extras]}
        by_id[ident] = (normalized, extras, note.get('revised_item'))
        edits.append(normalized)
        if ident in originals:
            original_month, original, _ = originals[ident]
            original['decision'] = decision
            original['reason'] = normalized['reason']
            original['review_state'] = 'reviewed'
            normalized['original_month'] = original_month

    if review.get('schema') == REVIEWED:
        projected = set()
        for month, entries in review['months'].items():
            require(month in months, 'invalid_review_month')
            for entry in entries:
                ident = entry['candidate_id']
                require(ident in by_id and ident not in projected, 'invalid_review_candidate')
                note, extras, revised = by_id[ident]
                require(revised is not None and revised == entry['item'], 'review_item_mismatch')
                decision = note['decision']
                require(decision in {'keep', 'edit', 'add'}, 'invalid_review_decision')
                origin = {'keep': 'model', 'edit': 'manual_edit', 'add': 'manual_add'}[decision]
                item = _candidate(entry, ident, messages, zone, decision=decision, origin=origin,
                                  reason=note['reason'], extras=extras)
                require((item['anchor_date'] or '')[:7] == month and 'evidence_unmapped' not in item['errors'],
                        'invalid_review_evidence')
                item['review_state'] = 'selected'
                months[month]['reviewed'].append(item)
                note['month'] = month
                note['revised_candidate'] = item
                projected.add(ident)
        require(projected == {ident for ident, (_, _, revised) in by_id.items() if revised is not None},
                'missing_review_candidate')
    else:
        for ident, (note, extras, _) in by_id.items():
            if note['decision'] not in {'edit', 'split'}:
                continue
            month, _, entry = originals[ident]
            item = _candidate(entry, ident, messages, zone, decision=note['decision'], origin='model_with_review_note',
                              reason=note['reason'], extras=extras)
            item['review_state'] = 'change_requested'
            months[month]['reviewed'].append(item)
            note['month'] = month
        for supplement in review.get('supplements', []):
            ident, month = supplement['id'], supplement['month']
            require(ident not in by_id and ident not in originals and month in months, 'invalid_review_candidate')
            require(all(key in months for key in supplement.get('also_visible_in', [])), 'invalid_review_month')
            item = _candidate({'item': supplement}, ident, messages, zone, decision='add',
                              origin=supplement['origin'])
            require((item['anchor_date'] or '')[:7] == month and not item['errors'], 'invalid_review_evidence')
            item['review_state'] = 'selected'
            item['also_visible_in'] = supplement.get('also_visible_in', [])
            item['confirmed_by'] = supplement.get('confirmed_by')
            months[month]['reviewed'].append(item)
            note = {'candidate_id': ident, 'decision': 'add', 'month': month, 'revised_candidate': item,
                    'reason': supplement.get('confirmed_by'), 'extra_evidence': []}
            by_id[ident] = (note, (), supplement)
            edits.append(note)
    return edits


def prepare_calendar(bundle: Bundle, scope: dict, messages: list[Message], revision_id: str):
    validate_scope(bundle, scope)
    zone = ZoneInfo(bundle.plan['timezone'])
    mapped = resolve_source_map(bundle, messages, scope['chat_id'], scope['account_namespace'])
    months = {}
    originals = {}
    for month, data in sorted(bundle.results['months'].items()):
        require(MONTH.fullmatch(month))
        ready = set(data['ready_for_review'])
        candidates = []
        for number, entry in enumerate(data['all_candidates'], 1):
            ident = entry.get('candidate_id') or f'{month}-unparsed-{number:03}'
            require(isinstance(ident, str) and ident not in originals, 'duplicate_candidate')
            item = _candidate(entry, ident, mapped, zone, decision='unreviewed', origin='model')
            item['review_state'] = 'unreviewed'
            if ident in ready:
                require(item['owned'] and (item['anchor_date'] or '')[:7] == month, 'candidate_scope_mismatch')
            originals[ident] = (month, item, entry)
            candidates.append(item)
        require(ready <= {item['candidate_id'] for item in candidates}, 'unknown_ready_candidate')
        months[month] = {**data, 'all_candidates': candidates, 'reviewed': []}

    edits = _review_rows(bundle, months, originals, mapped, zone)
    controls = []
    for raw_control in (bundle.review or {}).get('controls', []):
        require(all(type(index) is int and index in mapped for index in raw_control['ids']), 'invalid_control_evidence')
        controls.append({**raw_control, 'evidence': [_ref(mapped[index]) for index in raw_control['ids']]})
    source_summary = {k: bundle.plan.get(k) for k in (
        'source_sha256', 'start', 'end_exclusive', 'timezone', 'model', 'thinking', 'stream',
        'message_count', 'completed_asr_sent', 'observed_days', 'undated_records_in_chat',
        'replies_without_in_slice_parent', 'first', 'last', 'by_month')}
    source_summary.update({'chat_id': scope['chat_id'], 'account_id': scope['account_namespace'],
                           'source_version_id': scope['source_id'], 'mapped_messages': len(mapped),
                           'review_schema': (bundle.review or {}).get('schema')})
    return {'schema': 'telegram-wrapped-annual-calendar-v1', 'revision_id': revision_id,
            'bundle_sha256': bundle.fingerprint, 'source_summary': source_summary,
            'months': months, 'edits': edits, 'controls': controls,
            'unprocessed_metrics': dict(NONMETRICS),
            'artifacts': {name: digest(body) for name, body in bundle.artifacts.items()}}


def calendar_metrics(calendar, base_metrics):
    picked = []
    themes = []
    months = calendar['months']
    for month, rows in months.items():
        chosen = {item['candidate_id']: item for item in rows['reviewed'] if item['review_state'] == 'selected'}
        for item in rows['all_candidates']:
            if item['candidate_id'] not in chosen and item['decision'] == 'unreviewed':
                chosen[item['candidate_id']] = item
        for item in chosen.values():
            if item['errors'] or not item['owned'] or (item['anchor_date'] or '')[:7] != month:
                continue
            entry = {**item, 'month': month, 'label': item['title'], 'explanation': item['description'],
                     'date': item['anchor_date'], 'quote': item['quote']['text'] if item['quote'] else None}
            if item['review_state'] == 'selected':
                picked.append(entry)
            if 'theme' in item['labels']:
                themes.append(entry)

    quoted = [item for item in picked if item['quote'] and 'quote' in item['labels']]
    quotes_by_month = {}
    for item in quoted:
        quotes_by_month.setdefault(item['month'], item)
    candidates = {
        'i2': themes,
        'i3': [item for item in picked if 'conversation' in item['labels']],
        'i4': [{**item, 'status': 'unknown'} for item in picked if 'event' in item['labels']],
        'i7': quoted,
        'i8': list(quotes_by_month.values()),
        'i14': [item for item in picked if 'unusual' in item['labels']],
        'i15': [item for item in picked if 'absurd' in item['labels']],
        'i16': [item for item in picked if item['quote'] and 'warm' in item['labels']],
        'i24': quoted[:5],
    }
    prepared = {}
    for mid, items in candidates.items():
        if not items:
            calendar['unprocessed_metrics'][mid] = 'В пакете нет кандидатов, подходящих для этого показателя.'
            continue
        details = {'items': items, 'source_revision': calendar['revision_id']}
        if mid == 'i2':
            details['winners'] = {month: None for month in months}
            details['selection'] = 'editorial_candidates'
        metrics = plain_result(MetricResult(
            mid, None if mid in {'i2', 'i4'} else len(items), 'candidates', MetricStatus.PARTIAL, METHOD,
            scope=base_metrics.get(mid, {}).get('scope', {}),
            evidence=tuple(_dedupe(ref for item in items for ref in item['evidence'])),
            warnings=('Редакторские кандидаты из сохранённого анализа. Отбор и покрытие переписки могут быть неполными.',),
            details=details))
        for name in ('name', 'definition'):
            if name in base_metrics.get(mid, {}):
                metrics[name] = base_metrics[mid][name]
        prepared[mid] = metrics
    return prepared


def main(argv=None):
    import psycopg

    from .postgres import Repository

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, required=True, help='Local directory with PLAN.json and RESULTS.json.')
    parser.add_argument('--run-id', required=True, help='Completed run with an exact source and period match.')
    args = parser.parse_args(argv)
    try:
        require(bool(re.fullmatch('[0-9a-f]{32}', args.run_id)), 'invalid_run_id')
        from .postgres import validate_local_calendar_dsn
        repo = Repository()
        validate_local_calendar_dsn(repo.dsn)
        result = repo.import_calendar(args.run_id, load_bundle(args.bundle))
    except ImportError as exc:
        parser.exit(1, f'calendar_import_failed: {exc}\n')
    except psycopg.Error:
        parser.exit(1, 'calendar_import_failed: database_error\n')
    except (OSError, ValueError, TypeError, KeyError):
        parser.exit(1, 'calendar_import_failed: invalid_input\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
