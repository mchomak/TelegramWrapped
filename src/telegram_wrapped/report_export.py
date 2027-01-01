"""Portable, offline reports from an already saved analytics run.

Exports intentionally omit source message records and local paths. Textual
aggregates, such as word tops, can nonetheless match an entire message (for
example, a one-word message). Reports contain sensitive aggregates and should
be reviewed before sharing. The share mode omits textual and structured values.
"""
from __future__ import annotations

import dataclasses
from datetime import date, datetime
from enum import Enum
import html
import json
import math
import os
from pathlib import Path
import re
import tempfile
import uuid
from collections.abc import Mapping
from collections import Counter
from typing import Any

# Message text is present in a few legacy analytics values, not only evidence.
# Strip it recursively rather than embedding a saved run verbatim in the page.
_DROP_KEYS = {
    'text', 'written_text', 'spoken_text', 'original_text', 'raw_text', 'asr_text',
    'phrase', 'sentence', 'quote', 'transcript', 'transcription', 'local_asr',
    'raw', 'raw_message', 'messages_raw', 'original_fields', 'source_text',
    'message_text', 'caption', 'matched_forms', 'forwarded_text', 'url', 'messages',
}
_SHARE_DROP_KEYS = {'participants', 'participant', 'authors', 'author', 'actor_id',
                    'sender_id', 'owner_id', 'name', 'display_name', 'by_actor',
                    'by_author', 'by_actor_month', 'person_aliases', 'identity_map'}
_LOCAL_DROP_KEYS = {
    'raw', 'raw_content', 'raw_attempts', 'raw_message', 'raw_json', 'messages_raw',
    'telegram_raw', 'original_fields', 'source_messages', 'local_asr', 'url',
    'analysis_config', 'lexical_snapshot', 'headers', 'authorization', 'password',
    'secret', 'api_key', 'access_token', 'refresh_token', 'session_token', 'dsn',
    'written_text', 'spoken_text', 'original_text', 'raw_text', 'asr_text',
    'source_text', 'message_text', 'transcript', 'transcription',
}
_PATH_RE = re.compile(r'(?i)(?:[a-z]:[\\/]|\\\\|(?:^|\s)/(?:[^\s/]+/)+)')
_CATEGORIES = {'a': 'Масштаб', 'b': 'Время', 'c': 'Голосовые', 'd': 'Привычки',
               'e': 'Реакции', 'f': 'Лексика', 'g': 'Юмор', 'h': 'Медиа',
               'i': 'Смысл и другие показатели', 'j': 'Сравнение'}


def _clean(value: Any, *, share: bool = False, local: bool = False) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = {field.name: getattr(value, field.name) for field in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return _clean(value.value, share=share, local=local)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Path):
        return None
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return '[локальный путь исключён]' if _PATH_RE.search(value) else value
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            key = str(key)
            lower = key.casefold()
            drop = lower in _DROP_KEYS
            if local:
                drop = lower in _LOCAL_DROP_KEYS or (
                    lower == 'messages' and isinstance(item, (Mapping, list, tuple)))
            if (drop or 'path' in lower or lower.endswith(('_file', '_api_key', '_database_url'))
                    or (share and (lower in _SHARE_DROP_KEYS or 'alias' in lower
                                   or 'actor' in lower or 'author' in lower))):
                continue
            if _PATH_RE.search(key):
                continue
            result[key] = _clean(item, share=share, local=local)
        return result
    if isinstance(value, (tuple, list, set, frozenset)):
        values = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else value
        return [_clean(item, share=share, local=local) for item in values]
    raise TypeError(f'Unsupported report value type: {type(value).__name__}')


def portable_result(run: Mapping[str, Any], *, share: bool = False) -> dict[str, Any]:
    """Build a JSON-compatible portable copy. The original run is untouched.

    `share` additionally removes participant fields and lexical/humour values.
    This is a privacy aid, not a guarantee of anonymity: aggregates can identify.
    """
    if not isinstance(run, Mapping):
        raise TypeError('run must be a mapping')
    # Private reproducibility inputs may contain complete local alias maps and
    # identities. They are never part of a portable export, regardless of mode.
    public_run = {key: value for key, value in run.items()
                  if key not in {'lexical_snapshot', 'analysis_config'}}
    data = _clean(public_run, share=share)
    metrics = data.get('metrics', {})
    if not isinstance(metrics, Mapping):
        raise ValueError('metrics must be a mapping keyed by metric ID')
    data['metrics'] = dict(sorted(metrics.items()))
    _copy_voice_winner_refs(run, data, share=share)
    from .core.semantic import STAGE_IDS
    semantic_ids = set().union(*STAGE_IDS.values())
    for metric_id, metric in data['metrics'].items():
        if metric_id in semantic_ids and isinstance(metric, dict):
            details = metric.get('details')
            if isinstance(details, dict) and isinstance(details.get('items'), list):
                allowed = {'date', 'event_date', 'month', 'status', 'topic', 'message_count', 'evidence', 'repeat_evidence'}
                details['items'] = [{k: v for k, v in item.items() if k in allowed}
                                    for item in details['items'] if isinstance(item, dict)]
                metric['export_notice'] = 'Candidate text and quotations omitted; inspect sources locally.'
        # These calculator details use complete phrases as dictionary keys.
        if metric_id.lower() in {'f5', 'f17'} and isinstance(metric, dict):
            metric.pop('details', None)
            metric['export_notice'] = 'Phrase text and phrase details omitted for privacy.'
    if share:
        # Fail closed: identifiers can occur in dictionary keys, arbitrary values,
        # evidence, warning strings and future calculator fields. Only retain
        # primitive scalar values and constrained registry metadata.
        safe_metrics = {}
        for metric_id, metric in data['metrics'].items():
            if not re.fullmatch(r'[a-j][0-9]+', metric_id) or not isinstance(metric, dict):
                continue
            value = metric.get('value')
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                value = None
            status = metric.get('status')
            if status not in {'computed', 'partial', 'unavailable', 'not_applicable', 'deferred', 'error'}:
                status = 'unknown'
            safe_metrics[metric_id] = {'metric_id': metric_id, 'value': value, 'status': status}
        data = {'schema_version': 1, 'metrics': safe_metrics,
                'export_notice': 'Identifiers, text, and structured values omitted; aggregates may remain sensitive.'}
    return data


def _copy_voice_winner_refs(run, data, *, share=False):
    # c4's messages are derived winner references. Copy only known fields.
    source_c4 = run.get('metrics', {}).get('c4')
    source_value = getattr(source_c4, 'value', None) if dataclasses.is_dataclass(source_c4) else source_c4.get('value') if isinstance(source_c4, Mapping) else None
    target_c4 = data['metrics'].get('c4')
    if isinstance(source_value, Mapping) and isinstance(target_c4, dict) and isinstance(target_c4.get('value'), dict):
        rows = source_value.get('messages')
        if isinstance(rows, (list, tuple)):
            target_c4['value']['messages'] = [
                _clean({k: row[k] for k in ('key', 'actor_id', 'timestamp', 'duration_seconds') if k in row}, share=share)
                for row in rows if isinstance(row, Mapping)
            ]


def render_history_json(runs, comparison, catalog) -> str:
    """Serialize selected saved results for explicit private local use."""
    cleaned_runs = []
    for run in runs:
        result = _clean(run, local=True)
        _copy_voice_winner_refs(run, result)
        longest = result['metrics'].get('d16', {}).get('value')
        if isinstance(longest, dict):
            # This field contains the complete original message body.
            for winner in longest.get('winners', []):
                winner.pop('text', None)
        result['status_counts'] = dict(Counter(
            metric['status'] for metric in result['metrics'].values()
        ))
        cleaned_runs.append(result)
    data = {
        'schema_version': 1,
        'kind': 'telegram-wrapped-local-history',
        'generated_at': datetime.now().astimezone().isoformat(),
        'privacy': 'private_local',
        'catalog': _clean(catalog, local=True),
        'runs': cleaned_runs,
        'comparison': _clean(comparison, local=True),
    }
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n'


def render_json(run: Mapping[str, Any], *, share: bool = False) -> str:
    return json.dumps(portable_result(run, share=share), ensure_ascii=False,
                      sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n'


def _chunks(parts, minimum=65536):
    """Coalesce encoder fragments to avoid one file write per JSON token."""
    pending = []
    size = 0
    for part in parts:
        pending.append(part)
        size += len(part)
        if size >= minimum:
            yield ''.join(pending)
            pending, size = [], 0
    if pending:
        yield ''.join(pending)


def _html_chunks(data):
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True,
                               separators=(',', ':'), allow_nan=False)
    categories: dict[str, list[tuple[str, Any]]] = {}
    from .core.semantic import STAGE_IDS
    semantic_ids = set().union(*STAGE_IDS.values())
    for metric_id, metric in data['metrics'].items():
        if metric_id in semantic_ids and isinstance(metric, dict):
            details = metric.get('details')
            if isinstance(details, dict) and isinstance(details.get('items'), list):
                allowed = {'date', 'event_date', 'month', 'status', 'topic', 'message_count', 'evidence', 'repeat_evidence'}
                details['items'] = [{k: v for k, v in item.items() if k in allowed}
                                    for item in details['items'] if isinstance(item, dict)]
                metric['export_notice'] = '????? ?????????? ? ?????? ?????????; ?????????? ????????? ????????.'
        categories.setdefault(metric_id[:1].lower(), []).append((metric_id, metric))
    yield '''<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Локальная аналитическая сводка</title>
<style>body{font:16px/1.5 system-ui,sans-serif;background:#f3f5fa;color:#202839;margin:0}
main{max-width:1060px;margin:auto;padding:24px}h1{margin-bottom:.2em}section{background:#fff;border:1px solid #dce2ed;border-radius:14px;padding:16px;margin:16px 0}
.metric{border-top:1px solid #e2e7ef;padding:12px 0}summary{cursor:pointer;font-weight:600}small{color:#57667d;font-weight:400}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f6f8fc;padding:12px;border-radius:8px}input{font:inherit;padding:10px;width:min(100%,420px);box-sizing:border-box;border:1px solid #aeb9ca;border-radius:8px}</style></head>
<body><main><h1>Локальная аналитическая сводка</h1><p>Содержит личные агрегаты. Проверьте данные перед передачей.</p>
<label>Поиск по показателям <input id="search" type="search" autocomplete="off"></label>'''
    yield '<section><h2>Параметры расчёта</h2>'
    for label, key in (('Период', 'period'), ('Часовой пояс', 'timezone'),
                       ('Покрытие', 'coverage_declaration'), ('Источники', 'source_manifest'),
                       ('Статусы', 'status_counts')):
        value = data.get(key)
        if key == 'coverage_declaration' and value is None:
            value = data.get('coverage')
        rendered = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) if value is not None else 'Не указано'
        yield '<p><strong>' + html.escape(label) + ':</strong> ' + html.escape(rendered) + '</p>'
    yield '</section>'
    for category, items in sorted(categories.items()):
        yield '<section><h2>' + html.escape(_CATEGORIES.get(category, category.upper())) + '</h2>'
        for metric_id, metric in items:
            title = metric.get('name') or metric.get('title') or metric_id if isinstance(metric, Mapping) else metric_id
            status = metric.get('status', 'unknown') if isinstance(metric, Mapping) else 'unknown'
            yield ('<details class="metric"><summary>' + html.escape(str(metric_id)) + ' · '
                   + html.escape(str(title)) + ' <small>' + html.escape(str(status))
                   + '</small></summary>')
            definition = metric.get('definition') if isinstance(metric, Mapping) else None
            if isinstance(definition, str) and definition:
                yield '<p><strong>Методика:</strong> ' + html.escape(definition) + '</p>'
            yield '<pre>'
            # Text node only: escaping <, >, and & is sufficient; leaving quotes
            # intact avoids expanding every JSON key to an HTML entity.
            for chunk in _chunks(encoder.iterencode(metric)):
                yield html.escape(chunk, quote=False)
            yield '</pre></details>'
        yield '</section>'
    yield '''</main>
<script>document.getElementById('search').addEventListener('input',function(){const q=this.value.toLocaleLowerCase();document.querySelectorAll('.metric').forEach(function(row){row.hidden=!row.textContent.toLocaleLowerCase().includes(q);});});</script>
</body></html>'''


def render_html(run: Mapping[str, Any], *, share: bool = False) -> str:
    return ''.join(_html_chunks(portable_result(run, share=share)))


def write_exports(run: Mapping[str, Any], output_dir: str | os.PathLike[str], *, share: bool = False) -> tuple[Path, Path]:
    """Atomically create a uniquely named JSON/HTML pair without overwriting."""
    folder = Path(output_dir)
    if not folder.is_dir():
        raise ValueError('output directory must exist')
    # UUID is independent of user-controlled names and avoids accidental clashes.
    stem = 'telegram-wrapped-' + uuid.uuid4().hex
    targets = (folder / (stem + '.json'), folder / (stem + '.html'))
    # One cleaned model is shared by the two exports; file contents are streamed
    # rather than retaining two complete report strings simultaneously.
    data = portable_result(run, share=share)
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True,
                               separators=(',', ':'), allow_nan=False)
    payloads = (_chunks(encoder.iterencode(data)), _html_chunks(data))
    written: list[Path] = []
    try:
        for target, payload in zip(targets, payloads):
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=folder, delete=False) as stream:
                temp = Path(stream.name)
                try:
                    for chunk in payload:
                        stream.write(chunk)
                    if target.suffix == '.json':
                        stream.write('\n')
                    stream.flush()
                    os.fsync(stream.fileno())
                except BaseException:
                    temp.unlink(missing_ok=True)
                    raise
            try:
                os.link(temp, target)  # fails rather than overwriting an existing file
                written.append(target)
            finally:
                temp.unlink(missing_ok=True)
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return targets
