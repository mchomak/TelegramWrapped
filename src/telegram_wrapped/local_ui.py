"""Loopback-only local interface for inspecting synthetic or owner-selected exports."""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
from datetime import date, datetime, timedelta, timezone as utc_timezone
from enum import Enum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import multiprocessing
from pathlib import Path
import secrets
import re
import stat
import os
import tempfile
import sqlite3
from contextlib import closing
from zoneinfo import ZoneInfo
import threading
import time
from urllib.parse import urlsplit, parse_qs
import webbrowser
from collections.abc import Mapping

from .analytics.models import AnalysisConfig, CoverageWindow
from .analytics.context import AnalysisContext
from .analytics.registry import METRIC_DEFINITIONS
from .analytics.lexical import LexicalOptions
from .core.cache import cache_fingerprint, code_version, load_cached_metrics, save_cached_metrics
from .core.dictionaries import load_lexical_options
from .core.source_candidates import find_candidates as discover_candidates
from .core.catalog import load_catalog, load_documents
from .core.sources import inspect_source, load_messages, load_pair, _read, _timestamp, _date, _message_type
from .core.runner import run_analysis
from .core.slices import calculate_slices
from .core.coverage import asr_coverage
from .core.storage import import_source
from .core.media import original_media_hashes, resolve_media, with_original_media_hashes
from .core.manifest import Source, Decision, Manifest
from .report_export import render_history_json, write_exports

_UI = Path(__file__).with_name('ui')
_PROJECT = Path(__file__).resolve().parents[2]
_MEDIA_TYPES = {'.ogg': 'audio/ogg', '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.m4a': 'audio/mp4', '.mp4': 'video/mp4', '.webm': 'video/webm', '.gif': 'image/gif', '.webp': 'image/webp', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg'}
_MEDIA_TYPES['.tgs'] = 'application/x-tgsticker'
_GALLERY_EVIDENCE = {'e1': 'e1', 'e6': 'e6', 'e8': 'e6', 'e10': 'e11', 'e11': 'e11', 'e12': 'e11', 'e13': 'e13'}
_GALLERY_PAGE = 10
_GALLERY_QUERY_BATCH = 200


def _safe_job_error(exc):
    """Classify only known errors; never expose arbitrary exception text."""
    if isinstance(exc, sqlite3.DatabaseError):
        return 'database_error', 'Ошибка локальной базы. Проверьте её целостность.'
    if isinstance(exc, json.JSONDecodeError):
        return 'invalid_json', 'Не удалось разобрать JSON выгрузки.'
    if isinstance(exc, ValueError):
        known = {
            'Unsupported Telegram export structure': ('unsupported_source', 'Структура выгрузки не поддерживается.'),
            'Different source history requires explicit reconciliation': ('source_conflict', 'Истории источников различаются; сопоставление невозможно.'),
            'Source conflict in original message fields': ('source_conflict', 'Исходные поля копий расходятся; сопоставление невозможно.'),
            'Conflicting duplicate message ID; source requires review': ('source_conflict', 'В источнике обнаружены конфликтующие записи.'),
            'Source identity incomplete for ASR pairing': ('source_conflict', 'Недостаточно данных для подтверждения пары с ASR.'),
        }
        if str(exc) in known:
            return known[str(exc)]
    return 'processing_error', 'Не удалось обработать источник или рассчитать метрики. Проверьте формат и параметры.'


def _chat_enriched(source, chat_id):
    chats = [chat for chat in source.get('chats', []) if chat.get('id') == chat_id]
    if len(chats) != 1:
        raise ValueError('chat missing or ambiguous')
    return chats[0].get('asr_present', 0) > 0


def _encode_lexical(options):
    values = {}
    for field in dataclasses.fields(LexicalOptions):
        value = getattr(options, field.name)
        values[field.name] = sorted(value) if isinstance(value, frozenset) else dict(value) if isinstance(value, Mapping) else value
    return values


def _decode_lexical(values):
    defaults = LexicalOptions()
    if not isinstance(values, dict) or set(values) != {field.name for field in dataclasses.fields(LexicalOptions)}:
        raise ValueError('invalid lexical snapshot')
    result = {}
    for name, value in values.items():
        default = getattr(defaults, name)
        if isinstance(default, frozenset):
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError('invalid lexical terms')
            value = frozenset(value)
        elif isinstance(default, Mapping):
            if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
                raise ValueError('invalid lexical aliases')
        elif type(value) is not type(default):
            raise ValueError('invalid lexical option')
        result[name] = value
    return LexicalOptions(**result)


def _snapshot_options(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get('schema_version') != 1 or not re.fullmatch(r'[0-9a-f]{64}', snapshot.get('sha256', '')):
        raise ValueError('invalid lexical snapshot')
    encoded = json.dumps(snapshot['options'], sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if hashlib.sha256(encoded).hexdigest() != snapshot.get('options_sha256'):
        raise ValueError('lexical snapshot checksum mismatch')
    return _decode_lexical(snapshot['options'])


def _encode_config(config):
    windows = []
    for key, window in config.chat_coverage.items():
        pair = isinstance(key, tuple)
        windows.append({'key_kind': 'account_chat' if pair else 'chat',
                        'account_id': key[0] if pair else None, 'chat_id': key[1] if pair else key,
                        'start': window.start.isoformat() if window.start else None,
                        'end': window.end.isoformat() if window.end else None,
                        'source': window.source, 'complete': window.complete})
    return {'schema_version': 1, 'timezone': config.timezone, 'period_start': config.period_start.isoformat(),
            'period_end': config.period_end.isoformat(), 'gap_seconds': config.gap_seconds,
            'long_gap_seconds': config.long_gap_seconds, 'owner_id': config.owner_id,
            'mode': config.mode, 'chat_coverage': windows}


def _decode_config(data):
    required = {'schema_version', 'timezone', 'period_start', 'period_end', 'gap_seconds',
                'long_gap_seconds', 'owner_id', 'mode', 'chat_coverage'}
    if not isinstance(data, dict) or set(data) != required or data['schema_version'] != 1 or not isinstance(data['chat_coverage'], list):
        raise ValueError('unsupported analysis configuration')
    windows = {}
    for item in data['chat_coverage']:
        if not isinstance(item, dict) or set(item) != {'key_kind', 'account_id', 'chat_id', 'start', 'end', 'source', 'complete'}:
            raise ValueError('invalid coverage')
        if item['key_kind'] not in ('account_chat', 'chat') or not isinstance(item['chat_id'], str) or not item['chat_id'] or type(item['complete']) is not bool:
            raise ValueError('invalid coverage')
        if item['account_id'] is not None and not isinstance(item['account_id'], str):
            raise ValueError('invalid coverage account')
        if item['key_kind'] == 'chat' and item['account_id'] is not None:
            raise ValueError('invalid coverage account')
        key = (item['account_id'], item['chat_id']) if item['key_kind'] == 'account_chat' else item['chat_id']
        if key in windows:
            raise ValueError('duplicate coverage')
        windows[key] = CoverageWindow(start=datetime.fromisoformat(item['start']) if item['start'] is not None else None,
            end=datetime.fromisoformat(item['end']) if item['end'] is not None else None,
            source=item['source'], complete=item['complete'])
    return AnalysisConfig(timezone=data['timezone'], period_start=datetime.fromisoformat(data['period_start']),
        period_end=datetime.fromisoformat(data['period_end']), gap_seconds=data['gap_seconds'],
        long_gap_seconds=data['long_gap_seconds'], owner_id=data['owner_id'], mode=data['mode'], chat_coverage=windows)


def _jsonable(value):
    if dataclasses.is_dataclass(value):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _pick_file():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        return filedialog.askopenfilenames(title='Выберите выгрузки Telegram', filetypes=[('JSON', '*.json')])
    finally:
        root.destroy()


def _pick_folder(title='Выберите папку для отчёта', *, initialdir=None):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        return filedialog.askdirectory(title=title, mustexist=True, initialdir=initialdir)
    finally:
        root.destroy()


def _catalog(documents=None):
    return load_catalog(_PROJECT, documents=documents)


def _normative_documents(documents=None):
    documents = documents if documents is not None else load_documents(_PROJECT)
    result = {}
    for name, document in documents.items():
        version = re.search(r'\u0412\u0435\u0440\u0441\u0438\u044f\s+([0-9]+(?:\.[0-9]+)*)', document['text'])
        result[name] = {'sha256': document['sha256'], 'version': version.group(1) if version else None}
    return result


class _JobCancelled(Exception):
    pass


def _slice_in_process(connection, path, pair_path, source, pair_source, chat_id, override, encoded, author, month, force, cache_dir, lexical_snapshot):
    try:
        config = _decode_config(encoded)
        lexical_options = _snapshot_options(lexical_snapshot) if lexical_snapshot else LexicalOptions()
        if inspect_source(path, chat_id_override=override)['sha256'] != source['sha256']:
            raise ValueError('source changed')
        if pair_path:
            if inspect_source(pair_path, chat_id_override=override)['sha256'] != pair_source['sha256']:
                raise ValueError('source changed')
            raw, enriched = (pair_path, path) if _chat_enriched(source, chat_id) else (path, pair_path)
            messages = load_pair(raw, enriched, chat_id, chat_id_override=override, timezone=config.timezone)
        else:
            messages = load_messages(path, chat_id, chat_id_override=override, timezone=config.timezone)
        expected = {source['sha256']} | ({pair_source['sha256']} if pair_path else set())
        if (any(not expected.issubset(set(message.source_refs)) for message in messages)
            or inspect_source(path, chat_id_override=override)['sha256'] != source['sha256']
            or (pair_path and inspect_source(pair_path, chat_id_override=override)['sha256'] != pair_source['sha256'])):
            raise ValueError('source changed')
        manifest = {'sources': [{'role': 'selected', 'sha256': source['sha256']}] + ([{'role': 'paired', 'sha256': pair_source['sha256']}] if pair_path else []),
                    'decisions': {'chat_id_override': override, 'slice_author_id': author, 'slice_month': month, 'slice_cache_version': 2}}
        version = code_version()
        cache_key = cache_fingerprint(source_manifest=manifest, account_id=None, chat_id=chat_id,
            config=config, lexical_options=lexical_options, code_version=version, registry_version=version,
            media_mode='unhashed', media_fingerprints={}, media_inventory_complete=True)
        cache_path = Path(cache_dir) / (cache_key + '.json')
        metrics = None if force else load_cached_metrics(cache_path, cache_key)
        cache_hit = metrics is not None
        if metrics is None:
            result = calculate_slices(messages, config, author_id=author, month=month, lexical_options=lexical_options)
            metrics = {key: _jsonable(value) for key, value in result.items()}
            if (inspect_source(path, chat_id_override=override)['sha256'] != source['sha256']
                or (pair_path and inspect_source(pair_path, chat_id_override=override)['sha256'] != pair_source['sha256'])):
                raise ValueError('source changed')
            if all(value.get('status') != 'error' for value in metrics.values()):
                save_cached_metrics(cache_path, cache_key, metrics)
        if (inspect_source(path, chat_id_override=override)['sha256'] != source['sha256']
            or (pair_path and inspect_source(pair_path, chat_id_override=override)['sha256'] != pair_source['sha256'])):
            raise ValueError('source changed')
        connection.send(('ok', metrics, cache_hit))
    except Exception:
        try:
            connection.send(('error', None, False))
        except (BrokenPipeError, OSError):
            pass
    finally:
        connection.close()


def _calculate_in_process(connection, path, pair_path, source, pair_source, chat_id, settings):
    """Compute in an isolated process; it never creates reports or changes the database."""
    try:
        config = _decode_config(settings['analysis_config'])
        if pair_path:
            raw_path, enriched_path = (pair_path, path) if _chat_enriched(source, chat_id) else (path, pair_path)
            messages = load_pair(raw_path, enriched_path, chat_id, chat_id_override=settings['chat_id_override'], timezone=config.timezone)
        else:
            messages = load_messages(path, chat_id, chat_id_override=settings['chat_id_override'], timezone=config.timezone)
        if inspect_source(path, chat_id_override=settings['chat_id_override'])['sha256'] != source['sha256'] or (pair_path and inspect_source(pair_path, chat_id_override=settings['chat_id_override'])['sha256'] != pair_source['sha256']):
            raise ValueError('source changed')
        expected = {source['sha256']} | ({pair_source['sha256']} if pair_path else set())
        if any(not expected.issubset(set(message.source_refs)) for message in messages):
            raise ValueError('source changed')
        messages = with_original_media_hashes(messages, settings['media_hashes'])
        results = run_analysis(messages, config, lexical_options=_decode_lexical(settings['lexical_options']))
        connection.send(('ok', {key: _jsonable(value) for key, value in results.items()}))
    except Exception:
        try:
            connection.send(('error', None))
        except (BrokenPipeError, OSError):
            pass
    finally:
        connection.close()


class LocalApplication:
    def __init__(self):
        self.token = secrets.token_urlsafe(32)
        self.repository = None
        if os.environ.get('TW_DATABASE_URL'):
            from .core.postgres import Repository
            self.repository = Repository()
        self.lock = threading.Lock()
        self.path = None
        self.source = None
        self.media_root = None
        self.media_roots = {}
        self.media_root_explicit = False
        self.media_tokens = {}
        self.pair_path = None
        self.pair_source = None
        self.chat_id_override = None
        self.dictionary_snapshot = None
        self.candidates = {'phase': 'idle'}
        self.candidate_paths = {}
        self.candidate_generation = None
        self.result = None
        self.current_run = None
        self.semantic_base = None
        self.saved_run_layers = (None, None, None)
        self.semantic_selected = None
        self.semantic_notice = ''
        self.job = {'phase': 'idle'}
        self.cancel_event = threading.Event()
        self.process = None
        self.slice = {'phase': 'idle'}
        self.slice_run = None
        documents = load_documents(_PROJECT)
        self.catalog = _catalog(documents)
        self.normative_documents = _normative_documents(documents)

    def select(self, data=None):
        data = data or {}
        override = data.get('chat_id_override') or None
        if override is not None and (not isinstance(override, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', override)):
            return {'error': 'ID чата должен содержать только латинские буквы, цифры, дефис или подчёркивание.'}
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Дождитесь завершения текущего расчёта.'}
        root = os.environ.get('TW_IMPORT_ROOT')
        if 'directory' in data:
            try:
                if root:
                    listing = self.browse(data)
                    if 'error' in listing:
                        return listing
                    files = {item['name']: item['path'] for item in listing['entries'] if not item['directory']}
                else:
                    folder = _pick_folder('Выберите папку с выгрузкой Telegram')
                    if not folder:
                        return {'cancelled': True}
                    files = {item.name: item for item in Path(folder).iterdir()
                             if item.is_file() and item.suffix.lower() == '.json'}
                selected = files.get('result.with-transcripts.json') or files.get('result.json')
                if selected is None:
                    if len(files) != 1:
                        return {'error': 'Не удалось определить JSON выгрузки. Выберите папку с result.json, result.with-transcripts.json или одним JSON-файлом.'}
                    selected = next(iter(files.values()))
                if root:
                    from .core.local_paths import resolve_source
                    selected = resolve_source(root, selected)
                path = str(selected)
            except (OSError, ValueError):
                return {'error': 'Папка выгрузки или JSON недоступны.'}
        elif root:
            from .core.local_paths import resolve_source
            try:
                requested = data.get('paths', [])
                if not isinstance(requested, list) or not 1 <= len(requested) <= 2 or not all(isinstance(x, str) for x in requested):
                    raise ValueError('invalid paths')
                path = [str(resolve_source(root, item)) for item in requested]
            except (ValueError, OSError):
                return {'error': 'Выберите JSON внутри папки импорта.'}
        else:
            path = _pick_file()
        if not path:
            return {'cancelled': True}
        paths = [path] if isinstance(path, str) else list(path)
        if len(paths) > 2:
            return {'error': 'Можно выбрать один источник или пару raw и enriched.'}
        path = paths[0]
        try:
            if override and any(_read(item)[1] != 'single_chat' for item in paths):
                return {'error': 'Явная карта ID поддерживается только для выгрузки одного чата.'}
            source = inspect_source(path, chat_id_override=override)
            pair_source = inspect_source(paths[1], chat_id_override=override) if len(paths) == 2 else None
        except Exception:
            return {'error': 'Не удалось прочитать JSON. Если ID отсутствует в выгрузке одного чата, укажите его перед выбором выгрузки.'}
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
            self.path, self.source, self.result = path, source, None
            self.media_root = Path(path).parent
            self.media_roots = {source['sha256']: Path(path).parent}
            if pair_source:
                self.media_roots[pair_source['sha256']] = Path(paths[1]).parent
            self.media_root_explicit = False
            self.media_tokens.clear()
            self.candidates = {'phase': 'idle'}
            self.candidate_paths = {}
            self.candidate_generation = None
            self.chat_id_override = override
            self.current_run = None
            self.semantic_base = None
            self.semantic_selected = None
            self.pair_path, self.pair_source = (paths[1], pair_source) if pair_source else (None, None)
            self.job = {'phase': 'idle'}
        return {'source': source, 'sources': [dict(info, filename=Path(item).name) for item, info in zip(paths, [source] + ([pair_source] if pair_source else []))]}

    def find_candidates(self, data):
        chat_id = data.get('chat_id')
        with self.lock:
            if self.candidates['phase'] == 'searching':
                return {'error': 'Поиск уже выполняется.'}
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Дождитесь завершения расчёта.'}
            if not self.path or not self.source or chat_id not in {chat['id'] for chat in self.source['chats']}:
                return {'error': 'Сначала выберите источник и чат.'}
            source_path, source_sha, override = self.path, self.source['sha256'], self.chat_id_override
            generation = secrets.token_urlsafe(24)
            self.candidate_generation = generation
            self.candidates = {'phase': 'searching'}
            self.candidate_paths = {}
            threading.Thread(target=self._find_candidates, args=(source_path, source_sha, chat_id, override, generation), daemon=True).start()
        return {'started': True}

    def _find_candidates(self, source_path, source_sha, chat_id, override, generation):
        try:
            if inspect_source(source_path, chat_id_override=override)['sha256'] != source_sha:
                raise ValueError('source changed')
            result = discover_candidates(source_path, chat_id=chat_id, chat_id_override=override)
            if inspect_source(source_path, chat_id_override=override)['sha256'] != source_sha:
                raise ValueError('source changed')
            candidates, paths = [], {}
            for item in result['candidates']:
                token = secrets.token_urlsafe(24)
                if item['status'] == 'matching':
                    paths[token] = (str(Path(source_path).parent / item['filename']), item['sha256'], chat_id)
                candidates.append({**item, 'id': token})
            with self.lock:
                if self.candidate_generation != generation or self.path != source_path or not self.source or self.source['sha256'] != source_sha:
                    return
                self.candidate_paths = paths
                self.candidates = {'phase': 'completed', 'candidates': candidates,
                                   'truncated': result['truncated'], 'skipped_oversized': result['skipped_oversized']}
        except (OSError, ValueError, TypeError):
            with self.lock:
                if self.candidate_generation == generation and self.path == source_path:
                    self.candidates = {'phase': 'unavailable', 'error': 'Поиск недоступен. Выберите второй файл вручную; учитывается ограничение 16 МиБ.'}

    def candidate_state(self):
        with self.lock:
            return dict(self.candidates)

    def choose_candidate(self, data):
        token = data.get('id')
        with self.lock:
            candidate = self.candidate_paths.get(token) if isinstance(token, str) else None
            source_path, source_sha, override = self.path, self.source['sha256'] if self.source else None, self.chat_id_override
            generation = self.candidate_generation
            if not candidate or self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Кандидат недоступен или расчёт уже начат.'}
        path, digest, chat_id = candidate
        if data.get('chat_id') != chat_id:
            return {'error': 'Чат изменился; повторите поиск.'}
        try:
            if inspect_source(source_path, chat_id_override=override)['sha256'] != source_sha:
                raise ValueError('source changed')
            info = inspect_source(path, chat_id_override=override)
            if info['sha256'] != digest:
                raise ValueError('candidate changed')
        except (OSError, ValueError, TypeError):
            return {'error': 'Источник или кандидат изменился; повторите поиск.'}
        with self.lock:
            if self.candidate_generation != generation or self.candidate_paths.get(token) != candidate or self.path != source_path or not self.source or self.source['sha256'] != source_sha or self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Источник изменился; повторите поиск.'}
            self.pair_path, self.pair_source = path, info
            self.media_roots[info['sha256']] = Path(path).parent
        return {'selected': True, 'source': info}

    def select_dictionary(self):
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Дождитесь завершения расчёта.'}
        path = _pick_file()
        if not path:
            return {'cancelled': True}
        if not isinstance(path, str):
            if len(path) != 1:
                return {'error': 'Выберите один файл.'}
            path = path[0]
        try:
            raw = Path(path).read_bytes()
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError('dictionary too large')
            before = hashlib.sha256(raw).hexdigest()
            with tempfile.TemporaryDirectory(prefix='tw-dictionary-') as temporary:
                immutable_copy = Path(temporary) / 'dictionary.json'
                immutable_copy.write_bytes(raw)
                options = load_lexical_options(immutable_copy)
            encoded = _encode_lexical(options)
            options_sha256 = hashlib.sha256(json.dumps(encoded, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()
            snapshot = {'schema_version': 1, 'sha256': before, 'options': encoded, 'options_sha256': options_sha256}
        except (OSError, ValueError, TypeError):
            return {'error': 'Не удалось прочитать словарь. Проверьте формат JSON.'}
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Дождитесь завершения расчёта.'}
            self.dictionary_snapshot = snapshot
        return {'selected': True, 'sha256': before}

    def clear_dictionary(self):
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Дождитесь завершения расчёта.'}
            self.dictionary_snapshot = None
        return {'cleared': True}

    def export(self, data):
        share = data.get('share', False)
        if not isinstance(share, bool):
            return {'error': 'Некорректный режим экспорта.'}
        with self.lock:
            run = self.current_run
            if run is None or self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Сначала откройте или завершите расчёт.'}
        folder = os.environ.get('TW_OUTPUT_DIR') if self.repository else _pick_folder()
        if not folder:
            return {'cancelled': True}
        try:
            files = write_exports({key: value for key, value in run.items() if key not in ('analysis_config', 'lexical_snapshot')}, folder, share=share)
        except (ValueError, OSError, TypeError):
            return {'error': 'Не удалось сохранить отчёт в выбранную папку.'}
        return {'files': [path.name for path in files], 'folder': folder, 'share': share}

    def export_history(self, data, *, active_only=False):
        if not self.repository:
            return {'error': 'Полный JSON истории доступен в PostgreSQL.'}
        ids = data.get('run_ids', [])
        if (not isinstance(ids, list)
                or any(not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{32}', value) for value in ids)
                or len(set(ids)) != len(ids)):
            return {'error': 'Проверьте выбранные расчёты.'}
        if active_only:
            with self.lock:
                active = (self.current_run or {}).get('run_id')
            if not active or ids != [active]:
                return {'error': 'Откройте сохранённый расчёт для экспорта.'}

        def pages(list_rows, **filters):
            page_size = 100
            offset = 0
            while True:
                rows = list_rows(limit=page_size, offset=offset, **filters)
                yield from rows
                if len(rows) < page_size:
                    break
                offset += page_size

        if not ids:
            ids = [item['id'] for item in pages(self.repository.list_runs, status='completed')]
        if not ids:
            return {'error': 'Завершённых расчётов пока нет.'}

        from .core import semantic_jobs
        from .core.semantic_ui import overlay, project_calendar
        from .core.comparison import project_metrics
        runs = []
        attached = {}
        for run_id in ids:
            run = self.repository.get_run(run_id)
            if run is None or run.get('run_status') != 'completed':
                return {'error': 'Один из выбранных расчётов недоступен или не завершён.'}
            revisions = semantic_jobs.history(self.repository, run_id)
            calendar = self.repository.get_calendar(run_id)
            comparison = self.repository.comparison_for_run(run_id)
            if comparison:
                attached[comparison['id']] = comparison
            current = project_metrics(project_calendar(overlay(run, revisions), calendar), comparison)
            current['semantic_revision_history'] = [
                {key: revision[key] for key in (
                    'id', 'run_id', 'status', 'metrics', 'stage', 'model', 'created_at', 'updated_at', 'error',
                ) if key in revision}
                for revision in revisions
            ]
            current['calendar'] = calendar
            runs.append(current)

        comparisons = list(attached.values())
        included = set(ids)
        for item in pages(self.repository.list_comparisons):
            if item['id'] in attached:
                continue
            snapshot = self.repository.get_comparison(item['id'])
            if snapshot is None:
                continue
            used = {row.get('run_id') for group in ('cohort', 'exclusions') for row in snapshot.get(group, [])}
            if used and used <= included:
                comparisons.append(snapshot)
        return {'report': render_history_json(runs, comparisons, self.catalog)}

    def draft(self, data):
        action = data.get('action')
        if action not in ('get', 'add', 'remove', 'move', 'note', 'favorite'):
            return {'error': 'Неизвестное действие с черновиком.'}
        with self.lock:
            run = self.current_run
            if not run or not isinstance(run.get('chat_id'), str):
                return {'error': 'Откройте результат выбранного чата.'}
            chat = run['chat_id']
            source = run.get('source', {})
            namespace = source.get('draft_namespace') or source.get('sha256') if isinstance(source, dict) else None
            if not isinstance(namespace, str) or not re.fullmatch(r'[0-9a-f]{64}', namespace):
                return {'error': 'Неизвестен отпечаток источника; черновик без него открыть нельзя.'}
            key = hashlib.sha256(json.dumps([namespace, chat], ensure_ascii=False).encode('utf-8')).hexdigest()
            if 'scope' in data and data['scope'] != key:
                return {'error': 'Расчёт сменился. Откройте нужный чат и повторите действие.'}
            folder = Path(os.environ.get('TW_DRAFTS_DIR') or (Path(os.environ['TW_DATA_DIR']) / 'drafts' if os.environ.get('TW_DATA_DIR') else _PROJECT / 'data_local' / 'drafts'))
            target = folder / (key + '.json')
            legacy = folder / (hashlib.sha256(json.dumps([None, chat], ensure_ascii=False).encode('utf-8')).hexdigest() + '.json')
            try:
                folder.mkdir(parents=True, exist_ok=True)
                if folder.is_symlink() or getattr(folder.lstat(), 'st_file_attributes', 0) & 0x400:
                    raise ValueError('unsafe draft directory')
                if legacy.exists() or legacy.is_symlink():
                    return {'error': 'Обнаружен старый черновик без идентификатора источника. Он сохранён в data_local/drafts; автоматическое сопоставление отключено.'}
                items, favorites = [], []
                if target.exists() or target.is_symlink():
                    info = target.lstat()
                    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                        raise ValueError('unsafe draft file')
                    saved = json.loads(target.read_text(encoding='utf-8'))
                    if saved.get('schema_version') != 2 or saved.get('chat_id') != chat or saved.get('source_sha256') != namespace or not isinstance(saved.get('items'), list):
                        raise ValueError('unrecognised draft file')
                    items = saved['items']
                    favorites = saved.get('favorites', [])
                    if not all(isinstance(item, dict) and item.get('metric_id') in METRIC_DEFINITIONS and isinstance(item.get('note'), str) for item in items):
                        raise ValueError('invalid draft items')
                    if not isinstance(favorites, list) or any(not isinstance(item, str) or item not in METRIC_DEFINITIONS for item in favorites):
                        raise ValueError('invalid favorites')
                result = {'items': items, 'favorites': favorites, 'scope': key}
                if action == 'get':
                    return result
                metric_id = data.get('metric_id')
                if not isinstance(metric_id, str):
                    return {'error': 'Показатель отсутствует в текущем результате.'}
                metric = run.get('metrics', {}).get(metric_id)
                if metric_id not in METRIC_DEFINITIONS or not isinstance(metric, dict):
                    return {'error': 'Показатель отсутствует в текущем результате.'}
                index = next((i for i, item in enumerate(items) if item['metric_id'] == metric_id), None)
                if action == 'favorite':
                    selected = data.get('selected')
                    if type(selected) is not bool:
                        return {'error': 'Укажите, нужно ли сохранить показатель в избранном.'}
                    if selected and metric_id not in favorites:
                        if metric.get('status') not in ('computed', 'partial'):
                            return {'error': 'Добавить можно только вычисленный или частичный показатель.'}
                        favorites.append(metric_id)
                    elif not selected and metric_id in favorites:
                        favorites.remove(metric_id)
                elif action == 'add':
                    if metric.get('status') not in ('computed', 'partial'):
                        return {'error': 'Добавить можно только вычисленный или частичный показатель.'}
                    if index is None:
                        items.append({'metric_id': metric_id, 'note': ''})
                elif index is None:
                    return {'error': 'Показателя нет в черновике.'}
                elif action == 'remove':
                    items.pop(index)
                elif action == 'note':
                    note = data.get('note')
                    if not isinstance(note, str) or len(note) > 4000:
                        return {'error': 'Заметка должна быть строкой не длиннее 4000 символов.'}
                    items[index]['note'] = note
                elif action == 'move':
                    direction = data.get('direction')
                    if direction not in ('up', 'down'):
                        return {'error': 'Укажите направление перемещения.'}
                    other = index + (-1 if direction == 'up' else 1)
                    if 0 <= other < len(items):
                        items[index], items[other] = items[other], items[index]
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, delete=False) as stream:
                    temporary = Path(stream.name)
                    try:
                        json.dump({'schema_version': 2, 'source_sha256': namespace, 'chat_id': chat,
                                   'items': items, 'favorites': favorites}, stream, ensure_ascii=False)
                        stream.flush()
                        os.fsync(stream.fileno())
                    except BaseException:
                        temporary.unlink(missing_ok=True)
                        raise
                try:
                    if target.exists():
                        os.replace(temporary, target)
                    else:
                        os.link(temporary, target)
                finally:
                    temporary.unlink(missing_ok=True)
                return result
            except (OSError, ValueError, TypeError, AttributeError):
                return {'error': 'Не удалось прочитать или сохранить локальный черновик.'}

    def select_pair(self):
        with self.lock:
            if not self.source:
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
        path = _pick_file()
        if not path:
            return {'cancelled': True}
        if not isinstance(path, str):
            if len(path) != 1:
                return {'error': 'Выберите один файл.'}
            path = path[0]
        try:
            if self.chat_id_override and _read(path)[1] != 'single_chat':
                return {'error': 'Явная карта ID поддерживается только для выгрузки одного чата.'}
            source = inspect_source(path, chat_id_override=self.chat_id_override)
        except Exception:
            return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
        with self.lock:
            if not self.source:
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
            self.pair_path, self.pair_source = path, source
            self.media_roots[source['sha256']] = Path(path).parent
        return {'source': source}

    def clear_pair(self):
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
            self.pair_path, self.pair_source = None, None
        return {'cleared': True}

    def browse(self, data):
        root = os.environ.get('TW_IMPORT_ROOT')
        if not root:
            return {'error': 'Папка импорта не настроена.'}
        relative = data.get('directory', '')
        try:
            if not isinstance(relative, str):
                raise ValueError()
            base = Path(root)
            if base.is_symlink() or not base.is_dir():
                raise ValueError()
            current = base
            if relative:
                from pathlib import PureWindowsPath
                rel = Path(relative)
                if rel.is_absolute() or PureWindowsPath(relative).drive or any(part in ('.', '..') for part in rel.parts):
                    raise ValueError()
                for part in rel.parts:
                    current = current / part
                    st = current.lstat()
                    if current.is_symlink() or getattr(st, 'st_file_attributes', 0) & 0x400:
                        raise ValueError()
            if not current.is_dir() or not current.resolve().is_relative_to(base.resolve()):
                raise ValueError()
            entries = []
            for item in current.iterdir():
                st = item.lstat()
                if item.is_symlink() or getattr(st, 'st_file_attributes', 0) & 0x400:
                    continue
                if item.is_dir() or (item.is_file() and item.suffix.lower() == '.json'):
                    entries.append({'name': item.name, 'path': item.relative_to(base).as_posix(), 'directory': item.is_dir()})
            return {'directory': relative, 'entries': sorted(entries, key=lambda x: (not x['directory'], x['name'].casefold()))}
        except (OSError, ValueError):
            return {'error': 'Папка недоступна.'}

    def semantic_state(self):
        from .core import semantic_jobs
        unavailable = {'ready': False, 'reason': 'storage_unavailable', 'models': {}, 'overrides': {}, 'default': None}
        if not self.repository:
            return {'readiness': unavailable, 'history': [], 'notice': self.semantic_notice}
        ready = unavailable
        try:
            ready = semantic_jobs.readiness(self.repository)
            from .core.semantic_ui import benchmark_profiles
            ready['benchmarks'] = benchmark_profiles(ready.get('models', {}), _PROJECT / 'docs' / 'semantic' / 'benchmark-results-v1.json')
        except Exception:
            pass
        try:
            with self.lock:
                base = self.semantic_base
                selected = self.semantic_selected
                run_id = (base or self.current_run or {}).get('run_id')
                layers = self.saved_run_layers
            revisions = semantic_jobs.history(self.repository, run_id) if run_id else []
            if base:
                from .core.semantic_ui import overlay, project_calendar
                from .core.comparison import project_metrics
                visible = revisions
                if selected:
                    visible = [r for r in revisions if r['id'] == selected]
                run = overlay(base, visible)
                if layers[0] == run_id:
                    run = project_metrics(project_calendar(run, layers[1]), layers[2])
                with self.lock:
                    if (self.semantic_base is base and self.semantic_selected == selected
                            and self.saved_run_layers is layers and self.current_run
                            and self.current_run.get('run_id') == run_id):
                        previous = self.current_run
                        self.current_run = run
                        self.media_tokens = {token: (entry[0], entry[1], run if entry[2] is previous else entry[2]) for token, entry in self.media_tokens.items()}
                        if self.result:
                            self.result = {**self.result, 'metrics': run['metrics']}
                    else:
                        revisions = []
            projected = []
            for revision in revisions:
                item = {k: v for k, v in revision.items() if k not in ('metrics', 'snapshot')}
                snapshot = revision.get('snapshot', {})
                item['snapshot'] = {k: snapshot.get(k, {}) for k in ('stages', 'assignments', 'versions')}
                item['snapshot']['kind'] = snapshot.get('kind')
                item['snapshot']['profiles'] = {ident: {k: v for k, v in profile.items() if k in semantic_jobs.PUBLIC_PROFILE}
                                                for ident, profile in snapshot.get('profiles', {}).items() if isinstance(profile, dict)}
                projected.append(item)
            return {'readiness': ready, 'history': projected, 'selected': selected, 'notice': self.semantic_notice}
        except Exception:
            return {'readiness': unavailable, 'history': [], 'notice': self.semantic_notice}

    def semantic_start(self, data):
        run_id = (self.current_run or {}).get('run_id')
        stages, assignments, force = data.get('stages'), data.get('assignments', {}), data.get('force', False)
        if not self.repository or not isinstance(run_id, str) or not re.fullmatch(r'[0-9a-f]{32}', run_id):
            return {'error': 'Откройте сохранённый результат PostgreSQL.'}
        if (stages is not None and (not isinstance(stages, list) or not stages or len(set(stages)) != len(stages) or any(s not in ('themes', 'events') for s in stages))) or not isinstance(assignments, dict) or any(k not in ('themes', 'events') or not isinstance(v, str) for k, v in assignments.items()) or type(force) is not bool:
            return {'error': 'Проверьте этапы и назначения моделей.'}
        try:
            from .core import semantic_jobs
            revision = semantic_jobs.enqueue(self.repository, run_id, assignments=assignments, stages=stages, force=force)
            with self.lock:
                if self.current_run and self.current_run.get('run_id') == run_id:
                    self.semantic_selected = None
            return {'revision_id': revision}
        except Exception:
            return {'error': 'Смысловой анализ недоступен. Проверьте worker, модели и миграцию.'}

    def semantic_control(self, data):
        revision, action = data.get('revision_id'), data.get('action')
        run_id = (self.current_run or {}).get('run_id')
        if not self.repository or not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{32}', revision) or action not in ('pause', 'resume', 'retry', 'cancel', 'open'):
            return {'error': 'Некорректное действие.'}
        try:
            from .core import semantic_jobs
            item = semantic_jobs.get(self.repository, revision)
            if not item or item['run_id'] != run_id:
                return {'error': 'Версия не относится к открытому результату.'}
            if action == 'open':
                with self.lock:
                    if not self.current_run or self.current_run.get('run_id') != run_id:
                        return {'error': 'Открытый результат изменился.'}
                    self.semantic_selected = revision
            else:
                semantic_jobs.control(self.repository, revision, action)
            return {'ok': True}
        except Exception:
            return {'error': 'Действие недоступно для этого состояния.'}

    def compare(self, data):
        if not self.repository:
            return {'error': 'Сравнение доступно в PostgreSQL.'}
        ids = data.get('run_ids')
        if not isinstance(ids, list) or not 2 <= len(ids) <= 100 or any(not isinstance(x, str) or not re.fullmatch(r'[0-9a-f]{32}', x) for x in ids) or len(set(ids)) != len(ids):
            return {'error': 'Выберите от двух разных результатов.'}
        observed = data.get('observed', False)
        if type(observed) is not bool:
            return {'error': 'Проверьте режим покрытия для сравнения.'}
        mappings, rules = data.get('friend_mappings', {}), data.get('rules', {})
        if not isinstance(mappings, dict) or any(key not in ids or not isinstance(value, dict) or value.get('confirmed') is not True or not isinstance(value.get('key'), str) or not re.fullmatch(r'[A-Za-z0-9_:-]{1,128}', value['key']) for key, value in mappings.items()):
            return {'error': 'Подтвердите каждый идентификатор друга.'}
        if not isinstance(rules, dict) or set(rules) - {'min_responses'} or ('min_responses' in rules and (type(rules['min_responses']) is not int or not 1 <= rules['min_responses'] <= 1000000)):
            return {'error': 'Проверьте минимальное число ответов.'}
        entries = []
        for run_id in ids:
            run, features = self.repository.get_run(run_id), self.repository.get_features(run_id)
            if run is None or features is None:
                return {'error': '\u0414\u0430\u043d\u043d\u044b\u0435 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u044b.'}
            run['status'] = run.get('run_status', 'completed')
            entry = {'run': run, 'features': features}
            try:
                from .core import semantic_jobs
                from .core.semantic_ui import overlay
                semantic = overlay(run, semantic_jobs.history(self.repository, run_id))
                if semantic['semantic_revisions']:
                    entry['semantic_metrics'] = semantic['metrics']
            except Exception:
                pass
            if run_id in mappings:
                namespace = run.get('account_namespace')
                if not isinstance(namespace, str) or not namespace:
                    return {'error': 'Для подтверждения собеседника нужно пространство аккаунта.'}
                key = mappings[run_id]['key']
                prefix = namespace + ':'
                if ':' not in key:
                    key = prefix + key
                if not key.startswith(prefix) or not re.fullmatch(r'[A-Za-z0-9_:-]{1,128}', key):
                    return {'error': 'Укажите стабильный ID собеседника или ключ из пространства этого аккаунта.'}
                entry.update(friend_key=key, friend_key_confirmed=True)
            entries.append(entry)
        from .core.comparison import compute_comparison
        snapshot = compute_comparison(entries, rules, observed=observed)
        self.repository.save_comparison(snapshot)
        with self.lock:
            layers = self.saved_run_layers
        if any(row['run_id'] == layers[0] for row in snapshot['cohort']):
            current_comparison = self.repository.comparison_for_run(layers[0])
            with self.lock:
                if self.saved_run_layers is layers:
                    self.saved_run_layers = (layers[0], layers[1], current_comparison)
        return {'snapshot': snapshot}

    def open_comparison(self, data):
        comparison_id = data.get('id')
        if not self.repository or not isinstance(comparison_id, str) or not re.fullmatch(r'[0-9a-f]{32}', comparison_id):
            return {'error': 'Сравнение недоступно.'}
        snapshot = self.repository.get_comparison(comparison_id)
        if not snapshot:
            return {'error': 'Сохранённое сравнение не найдено.'}
        runs_without_titles = {item['run_id'] for key in ('cohort', 'exclusions')
                               for item in snapshot.get(key, []) if item.get('run_id') and not item.get('title')}
        titles = self.repository.run_titles(sorted(runs_without_titles)) if runs_without_titles else {}
        return {'snapshot': snapshot, 'titles': titles}

    def history(self, *, grouped=False, **filters):
        if self.repository:
            return [{**row, 'modified_at': row['created_at'].isoformat()} for row in self.repository.list_runs(**filters)]
        folder = _PROJECT / 'data_local' / 'runs'
        if not folder.is_dir():
            return []
        runs = []
        for path in folder.glob('run-*.json'):
            match = re.fullmatch(r'run-([0-9a-f]{32})\.json', path.name)
            if not match:
                continue
            try:
                st = path.lstat()
                if not stat.S_ISREG(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
                    continue
                if path.resolve().parent != folder.resolve():
                    continue
                summary = {'id': match.group(1), 'modified_at': datetime.fromtimestamp(st.st_mtime).astimezone().isoformat()}
                if grouped:
                    run = json.loads(path.read_text(encoding='utf-8'))
                    summary.update({field: run.get(field) for field in (
                        'title', 'chat_id', 'chat_type', 'chat_username', 'owner_id', 'participants',
                        'mode', 'period_start', 'period_end', 'timezone')})
                    summary['status'] = 'completed'
                    summary['message_count'] = run.get('metrics', {}).get('a1', {}).get('value')
                    source = run.get('source', {})
                    namespace = source.get('draft_namespace') or source.get('sha256')
                    summary['_group'] = (run.get('account_namespace'), run.get('chat_id'), namespace) if namespace else None
                runs.append(summary)
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        runs.sort(key=lambda row: row['modified_at'], reverse=True)
        if not grouped:
            return runs
        chats = {}
        for run in runs:
            key = run.pop('_group') or (run['id'],)
            if key in chats:
                chats[key]['versions'].append(run)
            else:
                chats[key] = {**run, 'versions': []}
        return list(chats.values())

    def open_run(self, data):
        run_id = data.get('run_id', '')
        if not isinstance(run_id, str) or not re.fullmatch(r'[0-9a-f]{32}', run_id):
            return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
        if not self.repository and run_id not in {run['id'] for run in self.history()}:
            return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
        path = _PROJECT / 'data_local' / 'runs' / f'run-{run_id}.json'
        try:
            run = self.repository.get_run(run_id) if self.repository else json.loads(path.read_text(encoding='utf-8'))
            metrics = run['metrics']
            if not isinstance(metrics, dict) or set(metrics) != set(METRIC_DEFINITIONS) or not all(isinstance(v, dict) for v in metrics.values()):
                raise ValueError('invalid report')
        except (OSError, ValueError, KeyError, TypeError):
            return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
        calendar = self.repository.get_calendar(run_id) if self.repository else None
        comparison = self.repository.comparison_for_run(run_id) if self.repository else None
        if not run.get('participants'):
            source = run.get('source', {})
            hashes = [value for value in (source.get('sha256'), source.get('paired_sha256')) if isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value)] if isinstance(source, dict) else []
            database = _PROJECT / 'data_local' / 'core.sqlite3'
            if hashes and database.is_file() and isinstance(run.get('chat_id'), str):
                try:
                    with closing(sqlite3.connect(f'{database.as_uri()}?mode=ro', uri=True)) as db:
                        placeholders = ','.join('?' for _ in hashes)
                        rows = db.execute(f'''SELECT p.actor_id, p.display_name FROM participants p
                            JOIN sources s ON s.id=p.source_id WHERE s.sha256 IN ({placeholders})
                            AND s.chat_id=? AND s.account_id='' ORDER BY p.actor_id''', (*hashes, run['chat_id'])).fetchall()
                    participants = {}
                    for actor, name in rows:
                        if isinstance(actor, str) and actor:
                            participants.setdefault(actor, name if isinstance(name, str) and name else actor)
                    run['participants'] = [{'id': actor, 'name': name} for actor, name in participants.items()]
                except (OSError, sqlite3.Error):
                    pass
        with self.lock:
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Проверьте выбранные файлы и повторите попытку.'}
            hashes = {run.get('source', {}).get('sha256'), run.get('source', {}).get('paired_sha256')}
            if not self.source or self.source.get('sha256') not in hashes:
                self.media_root = None
                self.media_roots = {}
                self.media_root_explicit = False
            if self.repository and os.environ.get('TW_IMPORT_ROOT'):
                try:
                    from .core.local_paths import resolve_source
                    source_info = self.repository.get_import(run['source_version_id']) or {}
                    self.media_roots = {entry['sha256']: resolve_source(os.environ['TW_IMPORT_ROOT'], entry['path']).parent for entry in source_info.get('sources', [])}
                    self.media_root = next(iter(self.media_roots.values()), None)
                except (KeyError, OSError, ValueError):
                    self.media_roots = {}
                    self.media_root = None
            self.media_tokens.clear()
            self.result = {'run_id': run_id if self.repository else None, 'metrics': metrics, 'catalog': self.catalog, 'mode': run.get('mode'), 'asr_coverage': run.get('asr_coverage'), 'participants': run.get('participants', [])}
            self.result['title'] = run.get('title')
            self.current_run = run
            self.semantic_base = {**run, 'metrics': dict(run['metrics'])}
            self.saved_run_layers = (run_id, calendar, comparison)
            self.semantic_selected = None
            self.job = {'phase': 'opened'}
        return {'opened': True}

    def calendar(self, data):
        run_id = data.get('run_id')
        with self.lock:
            active_id = (self.current_run or {}).get('run_id')
        if not self.repository or not active_id or run_id != active_id:
            return {'error': 'Откройте сохранённый расчёт.'}
        return {'calendar': self.repository.get_calendar(run_id)}

    def calendar_evidence(self, data):
        error = {'error': 'Ссылка на доказательство календаря недоступна.'}
        month, section = data.get('month'), data.get('collection')
        candidate_index, evidence_index = data.get('candidate_index'), data.get('evidence_index')
        reference = data.get('reference', 'evidence')
        if (not isinstance(month, str) or not re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', month)
                or section not in ('reviewed', 'all_candidates')
                or type(candidate_index) is not int or candidate_index < 0
                or reference not in ('anchor', 'evidence')
                or (reference == 'evidence' and (type(evidence_index) is not int or evidence_index < 0))):
            return error
        run_id = data.get('run_id')
        with self.lock:
            run = self.current_run
        if not self.repository or not run_id or not run or run_id != run.get('run_id'):
            return error
        try:
            calendar = self.repository.get_calendar(run_id)
            if data.get('revision_id') != calendar['revision_id']:
                return error
            candidate = calendar['months'][month][section][candidate_index]
            key = candidate['anchor'] if reference == 'anchor' else candidate['evidence'][evidence_index]
            if (key['account_id'] != run['account_namespace'] or str(key['chat_id']) != str(run['chat_id'])
                    or type(key['message_id']) not in (str, int)):
                return error
            message = self.repository.get_message(run['source_version_id'], key['message_id'])
            if message is None:
                return error
            with self.lock:
                if (self.current_run or {}).get('run_id') != run_id:
                    return error
                return {'message': self._display_stored_message(message, run)}
        except (KeyError, IndexError, ValueError, TypeError):
            return error

    def select_media_root(self, data=None):
        with self.lock:
            run = self.current_run
        root = os.environ.get('TW_IMPORT_ROOT')
        if root:
            directory = (data or {}).get('directory', '')
            if 'error' in self.browse({'directory': directory}):
                return {'error': 'Папка медиа должна находиться внутри папки импорта.'}
            path = Path(root) / directory
        else:
            path = _pick_folder()
        if not path:
            return {'cancelled': True}
        with self.lock:
            if self.current_run is not run:
                return {'error': 'Открытый расчёт изменился. Выберите папку для текущей выгрузки.'}
            self.media_root = Path(path)
            self.media_root_explicit = True
            self.media_tokens.clear()
        return {'selected': True}

    def _media_descriptor(self, raw, source_sha=None):
        relative = raw.get('file') or raw.get('photo')
        kind = _message_type(raw)
        source_hashes = (source_sha,) if isinstance(source_sha, str) else source_sha or ()
        roots = (self.media_root,) if self.media_root_explicit or source_sha is None else tuple(
            self.media_roots.get(digest) for digest in source_hashes)
        roots = tuple(dict.fromkeys(root for root in roots if root is not None))
        original = self._media_file(relative, kind, roots)
        if kind in ('sticker', 'animation', 'gif') and (
            original['url'] is None or original.get('mime') in ('video/mp4', 'video/webm', 'application/x-tgsticker')
        ):
            thumbnail = self._media_file(raw.get('thumbnail'), kind, roots, image_only=True)
            if thumbnail['url'] is not None:
                if original['url'] is None:
                    return {**thumbnail, 'preview_only': True, 'reason': original['reason']}
                original['poster_url'] = thumbnail['url']
        return original

    def _media_file(self, relative, kind, roots, *, image_only=False):
        result = {'url': None, 'kind': kind, 'reason': 'Путь к медиа отсутствует.'}
        if not isinstance(relative, str) or not relative.strip():
            return result
        mime = _MEDIA_TYPES.get(Path(relative).suffix.lower())
        if mime is None or (image_only and not mime.startswith('image/')):
            return {**result, 'reason': 'Формат медиа не поддерживается.'}
        if not roots:
            return {**result, 'reason': 'Выберите папку архива с медиа.'}
        for root in roots:
            try:
                path = resolve_media(root, relative)
                if mime == 'application/x-tgsticker' and path.stat().st_size > 128 * 1024:
                    return {**result, 'reason': 'Файл TGS слишком большой для просмотра.'}
            except (ValueError, TypeError, OSError):
                continue
            token = secrets.token_urlsafe(24)
            self.media_tokens[token] = (root, relative, self.current_run)
            return {'url': '/api/media/' + token, 'kind': kind, 'reason': None, 'mime': mime}
        return {**result, 'reason': 'Файл отсутствует или путь небезопасен.'}

    def _add_message_media(self, displayed, raw, source_hashes):
        if raw.get('file') or raw.get('photo'):
            displayed['media'] = self._media_descriptor(raw, source_hashes)
        parts = raw.get('text_entities')
        if isinstance(parts, list) and all(isinstance(part, dict) and isinstance(part.get('text'), str) for part in parts):
            if ''.join(part['text'] for part in parts) == displayed['text'] and any(part.get('type') == 'custom_emoji' for part in parts):
                displayed['text_parts'] = [
                    {'text': part['text'], **({'media': self._media_descriptor(
                        {'file': part.get('document_id'), 'media_type': 'custom_emoji'}, source_hashes)}
                        if part.get('type') == 'custom_emoji' else {})}
                    for part in parts
                ]
        raw_reactions = (item for item in raw.get('reactions') or [] if isinstance(item, dict))
        for original, display in zip(raw_reactions, displayed['reactions']):
            if original.get('document_id'):
                display['media'] = self._media_descriptor(
                    {'file': original['document_id'], 'media_type': 'custom_emoji'}, source_hashes)

    def _gallery_rows(self, run, message_ids, database):
        if self.repository:
            rows = self.repository.get_media_messages(run['source_version_id'], message_ids)
            return {row['message_id']: (row['raw'], tuple(row['source_refs'] or ())) for row in rows}
        source = run['source']
        hashes = tuple(digest for digest in (source.get('sha256'), source.get('paired_sha256')) if digest)
        ids = ','.join('?' for _ in message_ids)
        sources = ','.join('?' for _ in hashes)
        rows = database.execute(f'''SELECT m.message_id, m.raw_json, s.sha256 FROM messages m
            JOIN sources s ON s.id=m.source_id
            WHERE s.chat_id=? AND s.account_id='' AND s.sha256 IN ({sources}) AND m.message_id IN ({ids})
            ORDER BY s.id''', (str(run['chat_id']), *hashes, *message_ids))
        indexed = {}
        for message_id, raw_json, digest in rows:
            if message_id not in indexed:
                indexed[message_id] = (json.loads(raw_json), [])
            indexed[message_id][1].append(digest)
        return indexed

    @staticmethod
    def _gallery_candidates(kind, raw):
        if kind == 'e1':
            for reaction in raw.get('reactions') or ():
                if isinstance(reaction, dict) and reaction.get('document_id'):
                    yield {'file': reaction['document_id'], 'media_type': 'custom_emoji'}, 'Реакция'
        elif kind == 'e6':
            for part in raw.get('text_entities') or ():
                if isinstance(part, dict) and part.get('type') == 'custom_emoji' and part.get('document_id'):
                    yield {'file': part['document_id'], 'media_type': 'custom_emoji'}, part.get('text') or 'Эмодзи'
        elif _message_type(raw) in (('sticker',) if kind == 'e11' else ('animation', 'gif')):
            yield raw, raw.get('sticker_emoji') or ('Стикер' if kind == 'e11' else 'GIF')

    def _gallery_page(self, run, metric_id, refs, offset, database, actor_id=None):
        items = []
        seen = set()
        missing = 0
        accounts = (run.get('account_namespace'),) if self.repository else (None, '')
        for start in range(0, len(refs), _GALLERY_QUERY_BATCH):
            positions = []
            batch = refs[start:start + _GALLERY_QUERY_BATCH]
            for position, ref in enumerate(batch, start):
                key = ref.get('key', ref) if isinstance(ref, dict) else None
                if isinstance(key, dict) and str(key.get('chat_id')) == str(run['chat_id']) and key.get('account_id') in accounts:
                    message_id = key.get('message_id')
                    if type(message_id) in (str, int):
                        positions.append((position, str(message_id)))
            if not positions:
                continue
            rows = self._gallery_rows(run, tuple(dict.fromkeys(mid for _, mid in positions)), database)
            for position, message_id in positions:
                if message_id not in rows:
                    continue
                raw, hashes = rows[message_id]
                if actor_id is not None and str(raw.get('from_id') or 'unknown') != actor_id:
                    continue
                for candidate, label in self._gallery_candidates(metric_id, raw or {}):
                    raw_path = candidate.get('file')
                    if not isinstance(raw_path, str):
                        continue
                    file_key = raw_path.strip().replace('\\', '/')
                    if file_key in seen:
                        continue
                    # The cursor follows distinct files, including several from one message.
                    candidate_offset = len(seen)
                    seen.add(file_key)
                    if candidate_offset < offset:
                        continue
                    media = self._media_descriptor(candidate, hashes)
                    if media['url']:
                        if len(items) == _GALLERY_PAGE:
                            return {'items': items, 'metric_id': metric_id, 'next_offset': candidate_offset, 'missing': missing}
                        items.append({'media': media, 'label': label, 'evidence_offset': position})
                    else:
                        missing += 1
        return {'items': items, 'metric_id': metric_id, 'next_offset': None, 'missing': missing}

    def _ranked_media_page(self, run, metric_id, offset, database, actor_id=None):
        metric = run['metrics'].get(metric_id, {})
        value, details = metric.get('value') or {}, metric.get('details', {})
        if actor_id is None:
            top, keys = value.get('top', []), details.get('preview_keys', [])
        else:
            top = value.get('by_actor', {}).get(actor_id, {}).get('top', [])
            keys = details.get('preview_keys_by_actor', {}).get(actor_id, [])
        end = min(offset + _GALLERY_PAGE, len(keys))
        accounts = (run.get('account_namespace'),) if self.repository else (None, '')
        positions = {}
        for index, ref in enumerate(metric.get('evidence', [])):
            key = ref.get('key', ref)
            if str(key.get('chat_id')) == str(run['chat_id']) and key.get('account_id') in accounts:
                positions.setdefault(str(key['message_id']), index)
        page_keys = [str(key['message_id']) for key in keys[offset:end]]
        allowed = tuple(message_id for message_id in page_keys if message_id in positions)
        rows = self._gallery_rows(run, allowed, database) if allowed else {}
        items = []
        for rank, message_id in enumerate(page_keys, offset):
            raw, hashes = rows.get(message_id, ({}, ()))
            if actor_id is not None and str(raw.get('from_id') or 'unknown') != actor_id:
                raw = {}
            media = self._media_descriptor(raw, hashes) if raw else {'url': None}
            label = raw.get('sticker_emoji') or ('Стикер' if metric_id == 'e10' else 'GIF')
            items.append({'media': media, 'label': label, 'count': top[rank]['count'],
                          'rank': rank + 1, 'evidence_offset': positions.get(message_id) if raw else None})
        return {'items': items, 'metric_id': metric_id, 'next_offset': end if end < len(keys) else None,
                'missing': sum(not item['media']['url'] for item in items)}

    def media_gallery(self, data):
        selector = data.get('metric_id')
        metric_id = _GALLERY_EVIDENCE.get(selector) if isinstance(selector, str) else None
        offset = data.get('offset', 0)
        ranked = data.get('ranked', False)
        actor_id = data.get('actor_id')
        if (metric_id is None or type(offset) is not int or offset < 0 or type(ranked) is not bool
            or ((ranked or actor_id is not None) and selector not in ('e10', 'e13'))
            or (actor_id is not None and (not isinstance(actor_id, str) or not 1 <= len(actor_id) <= 128))):

            return {'error': 'Некорректный запрос медиа.'}
        with self.lock:
            run = self.current_run
            if not run:
                return {'error': 'Сначала откройте результат чата.'}
            refs = run['metrics'].get(metric_id, {}).get('evidence', [])
            def read_page(database):
                if ranked:
                    return self._ranked_media_page(run, selector, offset, database, actor_id)
                return self._gallery_page(run, metric_id, refs, offset, database, actor_id)
            try:
                if self.repository:
                    return read_page(None)
                database = _PROJECT / 'data_local' / 'core.sqlite3'
                with closing(sqlite3.connect(f'{database.as_uri()}?mode=ro', uri=True)) as db:
                    return read_page(db)
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                return {'error': 'Не удалось прочитать медиа из локальной базы.'}

    @staticmethod
    def _display_message(row, zone, raw=None):
        if raw is None:
            raw = json.loads(row['raw_json'])
        text = raw.get('text', '')
        if isinstance(text, list):
            text = ''.join(part if isinstance(part, str) else part.get('text', '')
                           if isinstance(part, dict) and isinstance(part.get('text'), str) else '' for part in text)
        if not isinstance(text, str):
            text = ''
        asr = raw.get('local_asr')
        spoken = asr.get('text') if isinstance(asr, dict) and asr.get('status') == 'completed' and isinstance(asr.get('text'), str) else None
        reactions = []
        for reaction in raw.get('reactions') or []:
            if isinstance(reaction, dict):
                recent = []
                for event in reaction.get('recent') or []:
                    if not isinstance(event, dict):
                        continue
                    date, precision = _date(event.get('date'), zone)
                    actor = event.get('from_id')
                    recent.append({'actor_id': str(actor) if actor is not None else None,
                                   'occurred_at': date.isoformat() if date else None, 'precision': precision})
                count = reaction.get('count')
                count = count if type(count) is int and count >= 0 else None
                reactions.append({'emoji': reaction.get('emoji') or reaction.get('document_id'), 'count': count, 'recent_events': recent})
        return {'message_id': row['message_id'], 'date': raw.get('date'), 'date_unixtime': raw.get('date_unixtime'), 'timestamp': row['timestamp'],
                'author': raw.get('from'), 'author_id': raw.get('from_id'), 'text': text,
                'spoken_text': spoken, 'reply_to_message_id': raw.get('reply_to_message_id'),
                'reactions': reactions}

    def _display_stored_message(self, message, run):
        raw = message.metadata.get('telegram_raw')
        timestamp = message.timestamp.isoformat() if message.timestamp else None
        if isinstance(raw, dict):
            displayed = self._display_message(
                {'message_id': str(message.key.message_id), 'timestamp': timestamp},
                ZoneInfo(run.get('timezone') or 'UTC'), raw)
            self._add_message_media(displayed, raw, message.source_refs)
        else:
            displayed = {'message_id': str(message.key.message_id), 'date': None, 'date_unixtime': None,
            'timestamp': message.timestamp.isoformat() if message.timestamp else None,
            'author': message.actor_name, 'author_id': message.actor_id, 'text': message.written_text,
            'spoken_text': message.spoken_text or None,
            'reply_to_message_id': message.reply_to.message_id if message.reply_to else None,
            'reactions': [{'emoji': r.emoji, 'count': r.snapshot_count, 'recent_events': []} for r in message.reactions],
            'media': self._media_descriptor({'file': message.media_path, 'media_type': message.media_type}, message.source_refs or None) if message.media_path else None}
        return displayed

    def comparison_evidence(self, data):
        error = {'error': 'Ссылка на доказательство недоступна.'}
        comparison_id, run_id, metric_id = data.get('id'), data.get('run_id'), data.get('metric_id')
        row_index, candidate_index, offset = data.get('row'), data.get('candidate'), data.get('offset', 0)
        if not self.repository or any(not isinstance(x, str) or not re.fullmatch(r'[0-9a-f]{32}', x) for x in (comparison_id, run_id)) or metric_id not in ('e15', 'f4', *(f'j{i}' for i in range(1, 11))) or type(row_index) is not int or row_index < 0 or type(offset) is not int or offset < 0 or (candidate_index is not None and (type(candidate_index) is not int or candidate_index < 0)):
            return error
        try:
            snapshot = self.repository.get_comparison(comparison_id)
            row = snapshot['metrics'][metric_id]['rows'][row_index]
            if row['run_id'] != run_id:
                return error
            item = row if candidate_index is None else row['candidates'][candidate_index]
            refs = item.get('evidence')
            refs = refs if isinstance(refs, list) else [refs] if isinstance(refs, dict) else []
            ref = refs[offset]
            key = ref.get('key', ref)
            run = self.repository.get_run(run_id)
            if not isinstance(key, dict) or key.get('account_id') != run['account_namespace'] or str(key.get('chat_id')) != str(run['chat_id']) or isinstance(key.get('message_id'), bool) or not isinstance(key.get('message_id'), (str, int)):
                return error
            message = self.repository.get_message(run['source_version_id'], key['message_id'])
            if message is None:
                return error
            return {'message': {'message_id': str(message.key.message_id), 'date': None,
                'timestamp': message.timestamp.isoformat() if message.timestamp else None,
                'author_id': message.actor_id, 'text': message.written_text, 'spoken_text': message.spoken_text or None,
                'reply_to_message_id': message.reply_to.message_id if message.reply_to else None,
                'reactions': [{'emoji': r.emoji, 'count': r.snapshot_count, 'recent_events': []} for r in message.reactions], 'media': None}}
        except (KeyError, IndexError, TypeError, AttributeError):
            return error

    def evidence(self, data):
        metric_id, offset = data.get('metric_id'), data.get('offset', 0)
        if not isinstance(metric_id, str) or metric_id not in METRIC_DEFINITIONS or type(offset) is not int or offset < 0:
            return {'error': 'Некорректный запрос доказательства.'}
        with self.lock:
            run = self.current_run
            if not run:
                return {'error': 'Сначала откройте или рассчитайте локальный результат.'}
            metric = run['metrics'].get(metric_id, {})
            refs = metric.get('evidence', [])
            if not isinstance(refs, list) or offset >= len(refs):
                return {'error': 'Для этой позиции нет ссылки на сообщение.'}
            ref = refs[offset]
            total = len(refs)
        if not isinstance(ref, dict):
            return {'error': 'Этот тип ссылки на сообщение пока не поддерживается.'}
        key = ref.get('key', ref)
        if not isinstance(key, dict) or str(key.get('chat_id')) != str(run.get('chat_id')) or key.get('account_id') not in ((run.get('account_namespace'),) if self.repository else (None, '')):
            return {'error': 'Ссылка относится к другому чату или аккаунту.'}
        msg_id = key.get('message_id')
        if isinstance(msg_id, bool) or not isinstance(msg_id, (str, int)):
            return {'error': 'Идентификатор сообщения отсутствует.'}
        if self.repository:
            try:
                message = self.repository.get_message(run['source_version_id'], msg_id)
                if message is None:
                    return {'error': 'Сообщение отсутствует в версии источника.'}
                return {'metric_id': metric_id, 'offset': offset, 'total': total,
                        'message': self._display_stored_message(message, run), 'previous': None, 'following': None}
            except (KeyError, ValueError, TypeError):
                return {'error': '\u0414\u0430\u043d\u043d\u044b\u0435 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u044b.'}
        source = run.get('source', {})
        hashes = [digest for digest in (source.get('sha256'), source.get('paired_sha256'))
                  if isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest)] if isinstance(source, dict) else []
        database = _PROJECT / 'data_local' / 'core.sqlite3'
        if not hashes or not database.is_file():
            return {'error': 'Локальная база или источник этого результата недоступны.'}
        try:
            with closing(sqlite3.connect(f'{database.as_uri()}?mode=ro', uri=True)) as db:
                db.row_factory = sqlite3.Row
                placeholders = ','.join('?' for _ in hashes)
                row = db.execute(f'''SELECT m.*, s.sha256 AS source_sha256, a.status AS asr_status FROM messages m
                    JOIN sources s ON s.id=m.source_id
                    LEFT JOIN asr a ON a.source_id=m.source_id AND a.message_id=m.message_id
                    WHERE s.sha256 IN ({placeholders}) AND s.chat_id=? AND s.account_id=? AND m.message_id=?
                    ORDER BY CASE WHEN a.status='completed' THEN 0 ELSE 1 END LIMIT 1''',
                    (*hashes, str(run['chat_id']), '', str(msg_id))).fetchone()
                if row is None:
                    return {'error': 'Сообщение отсутствует в локальной базе выбранного результата.'}
                try:
                    config = _decode_config(run['analysis_config'])
                    zone = ZoneInfo(config.timezone)
                except (KeyError, ValueError, TypeError):
                    return {'error': 'Настройки времени исходного расчёта недоступны; доказательство недоступно.'}
                source_sha = row['source_sha256']
                ordered = []
                window = config.chat_coverage.get((None, str(run['chat_id'])), config.chat_coverage.get(str(run['chat_id'])))
                for stored in db.execute('SELECT * FROM messages WHERE source_id=?', (row['source_id'],)):
                    item = dict(stored)
                    raw = json.loads(item['raw_json'])
                    timestamp, _, _, _ = _timestamp(raw, zone)
                    if raw.get('type') == 'service':
                        continue
                    if timestamp is not None and (not (config.period_start.astimezone(utc_timezone.utc) <= timestamp.astimezone(utc_timezone.utc) < config.period_end.astimezone(utc_timezone.utc)) or (window and not window.contains(timestamp))):
                        continue
                    item['timestamp'] = timestamp.isoformat() if timestamp is not None else None
                    ordered.append((timestamp is None, timestamp.astimezone(utc_timezone.utc) if timestamp is not None else datetime.max.replace(tzinfo=utc_timezone.utc), str(item['message_id']), item))
                ordered.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
                matching = next((i for i, entry in enumerate(ordered) if entry[2] == str(msg_id)), None)
                if matching is None:
                    return {'error': 'Сообщение отсутствует в периоде исходного расчёта.'}
                row = ordered[matching][3]
                previous = following = None
                if matching > 0: previous = ordered[matching - 1][3]
                if matching + 1 < len(ordered): following = ordered[matching + 1][3]
                raw = json.loads(row['raw_json'])
                message = self._display_message(row, zone, raw)
                self._add_message_media(message, raw,
                                        (source_sha, *[digest for digest in hashes if digest != source_sha]))
                return {'metric_id': metric_id, 'offset': offset, 'total': total,
                        'message': message,
                        'previous': self._display_message(previous, zone) if previous else None,
                        'following': self._display_message(following, zone) if following else None}
        except (OSError, sqlite3.Error, ValueError, TypeError):
            return {'error': 'Не удалось прочитать сообщение из локальной базы.'}

    def start(self, data):
        with self.lock:
            if not self.source or not self.path:
                return {'error': 'Сначала выберите источник.'}
            if self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Расчёт уже выполняется.'}
            chat_id = str(data.get('chat_id', ''))
            chat = next((c for c in self.source['chats'] if c['id'] == chat_id), None)
            if not chat:
                return {'error': 'Выберите чат из списка.'}
            if self.pair_source and len([item for item in self.pair_source.get('chats', []) if item.get('id') == chat_id]) != 1:
                return {'error': 'Выбранный чат отсутствует или неоднозначен во втором источнике. Выберите соответствующую пару файлов.'}
            owner = data.get('owner_id')
            if owner not in [p['id'] for p in chat['participants']]:
                return {'error': 'Выберите владельца из списка стабильных ID.'}
            mode = data.get('mode', 'combined')
            force = data.get('force', False)
            if not isinstance(force, bool):
                return {'error': 'Некорректный параметр принудительного пересчёта.'}
            if mode not in ('written', 'spoken', 'combined'):
                return {'error': 'Неизвестный режим текста.'}
            try:
                defaults = AnalysisConfig()
                timezone = data.get('timezone', defaults.timezone)
                zone = ZoneInfo(timezone)
                start_mode = data.get('start_mode', 'custom')
                end_mode = data.get('end_mode', 'custom')
                if start_mode not in ('custom', 'first', 'last') or end_mode not in ('custom', 'first', 'last'):
                    raise ValueError('Invalid boundary mode')
                dated = []
                if start_mode != 'custom' or end_mode != 'custom':
                    for source_path in (self.path, self.pair_path):
                        if source_path:
                            dated.extend(m.timestamp for m in load_messages(source_path, chat_id, chat_id_override=self.chat_id_override, timezone=timezone) if m.timestamp is not None and not m.service)
                    if not dated:
                        return {'error': 'В выбранном чате нет сообщений с датой для границы периода.'}
                def boundary(mode, field, default, is_end):
                    if mode == 'custom':
                        return datetime.fromisoformat(data.get(field, default.isoformat()))
                    instants = [item.astimezone(utc_timezone.utc) for item in dated]
                    value = min(instants) if mode == 'first' else max(instants)
                    return (value + timedelta(microseconds=1) if is_end else value).astimezone(zone)
                start = boundary(start_mode, 'period_start', defaults.period_start, False)
                end = boundary(end_mode, 'period_end', defaults.period_end, True)
                if start.utcoffset() is None or end.utcoffset() is None:
                    raise ValueError('Offset is required')
                if any(item.astimezone(zone).utcoffset() != item.utcoffset() for item in (start, end)):
                    raise ValueError('Offset does not match timezone')
                coverage_start = data.get('coverage_start') or None
                coverage_end = data.get('coverage_end') or None
                complete = data.get('coverage_complete', False)
                if type(complete) is not bool or bool(coverage_start) != bool(coverage_end) or (complete and not coverage_start):
                    raise ValueError('Coverage requires both boundaries')
                coverage = {}
                if coverage_start:
                    cs = datetime.fromisoformat(coverage_start)
                    ce = datetime.fromisoformat(coverage_end)
                    if cs.utcoffset() is None or ce.utcoffset() is None or any(item.astimezone(zone).utcoffset() != item.utcoffset() for item in (cs, ce)):
                        raise ValueError('Coverage timezone invalid')
                    coverage[(None, chat_id)] = CoverageWindow(start=cs, end=ce, source='owner_declared', complete=complete)
                config = AnalysisConfig(owner_id=owner, mode=mode, timezone=timezone, period_start=start, period_end=end, chat_coverage=coverage)
            except (ValueError, TypeError, KeyError):
                return {'error': 'Проверьте часовой пояс и границы периода: ISO 8601 со смещением, окончание исключается.'}
            path, pair_path = self.path, self.pair_path
            source, pair_source = self.source, self.pair_source
            if pair_source and _chat_enriched(source, chat_id) == _chat_enriched(pair_source, chat_id):
                return {'error': 'Не удалось различить raw и enriched: выберите один файл с ASR и один без ASR.'}
            self.result = None
            self.current_run = None
            self.semantic_base = None
            self.semantic_selected = None
            self.semantic_notice = ''
            self.cancel_event.clear()
            if self.repository:
                try:
                    from .core.worker import enqueue_analysis
                    root = Path(os.environ['TW_IMPORT_ROOT'])
                    first, second = path, pair_path
                    if second and _chat_enriched(source, chat_id):
                        first, second = second, first
                    job = enqueue_analysis(self.repository, root, Path(first).relative_to(root).as_posix(), chat_id, config,
                        enriched=Path(second).relative_to(root).as_posix() if second else None,
                        chat_id_override=self.chat_id_override, lexical_options=_snapshot_options(self.dictionary_snapshot) if self.dictionary_snapshot else None, force=force)
                    self.job = {'phase': job['phase'], 'id': job.get('id'), 'run_id': job.get('run_id')}
                    if data.get('semantic', True) is True:
                        try:
                            from .core import semantic_jobs
                            assignments = data.get('semantic_assignments', {})
                            if not isinstance(assignments, dict):
                                raise ValueError('invalid assignments')
                            if job.get('id'):
                                semantic_jobs.attach(self.repository, job['id'], assignments=assignments)
                            elif job.get('run_id'):
                                semantic_jobs.enqueue(self.repository, job['run_id'], assignments=assignments)
                            else:
                                raise ValueError('missing job')
                        except Exception:
                            self.semantic_notice = 'Смысловой анализ не запущен: проверьте worker, модели и миграцию. Обычный расчёт продолжается.'
                    return {'started': True}
                except Exception:
                    return {'error': 'Не удалось поставить расчёт в очередь.'}
            self.job = {'phase': 'importing', 'started': time.time(), '_started_clock': time.monotonic()}
            threading.Thread(target=self._calculate, args=(path, pair_path, source, pair_source, chat_id, config, force), daemon=True).start()
        return {'started': True}

    def cancel(self):
        if self.repository:
            job = self.repository.cancel_job(self.job.get('id')) if self.job.get('id') else None
            if not job:
                return {'error': '\u041e\u0442\u043c\u0435\u043d\u0430 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0430.'}
            self.job = {'id': job['id'], 'phase': job['phase']}
            return {'cancelling': True}
        with self.lock:
            phase = self.job['phase']
            if phase == 'cancelling':
                return {'cancelling': True}
            if phase not in ('importing', 'calculating'):
                return {'error': 'Отмена доступна во время импорта и расчёта; сохранение завершается целиком.'}
            self.cancel_event.set()
            self.job['phase'] = 'cancelling'
            if self.process is not None and self.process.is_alive():
                self.process.terminate()
            return {'cancelling': True}

    def retry(self):
        if not self.repository or not self.job.get('id'):
            return {'error': 'Retry unavailable.'}
        job = self.repository.retry_job(self.job['id'])
        if not job:
            return {'error': 'Retry unavailable.'}
        self.job = {'id': job['id'], 'phase': job['phase']}
        return {'started': True}

    def slice_state(self):
        with self.lock:
            return dict(self.slice) if self.slice_run is self.current_run else {'phase': 'idle'}

    def start_slice(self, data):
        author, month = data.get('author_id') or None, data.get('month') or None
        force = data.get('force', False)
        if not isinstance(force, bool):
            return {'error': 'Некорректный параметр принудительного пересчёта.'}
        if author is not None and (not isinstance(author, str) or len(author) > 128):
            return {'error': 'Некорректный ID автора.'}
        if month is not None and (not isinstance(month, str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', month)):
            return {'error': 'Месяц укажите в формате ГГГГ-ММ.'}
        if author is None and month is None:
            return {'error': 'Выберите автора или месяц.'}
        with self.lock:
            run = self.current_run
            if self.slice['phase'] == 'calculating' or self.job['phase'] in ('queued', 'running', 'importing', 'analyzing', 'calculating', 'cancelling', 'saving'):
                return {'error': 'Дождитесь завершения текущей задачи.'}
            if not run or 'analysis_config' not in run:
                return {'error': 'Срез недоступен: исходный запуск не содержит полного конфига.'}
            if 'lexical_snapshot' not in run:
                return {'error': 'Срез недоступен: словарь исходного запуска не сохранён.'}
            try:
                _decode_config(run['analysis_config'])
                if run['lexical_snapshot'] is not None:
                    _snapshot_options(run['lexical_snapshot'])
            except (ValueError, TypeError, KeyError):
                return {'error': 'Срез недоступен: конфиг запуска неизвестен.'}
            if self.repository:
                if author and author != 'unknown' and author not in {str(p.get('id')) for p in run.get('participants', [])}:
                    return {'error': 'Unknown author.'}
                self.slice = {'phase': 'calculating'}
                self.slice_run = run
                threading.Thread(target=self._run_postgres_slice, args=(run, author, month, force), daemon=True).start()
                return {'started': True}
            source = run.get('source', {})
            if (not self.path or not Path(self.path).is_file() or not self.source
                or source.get('sha256') != self.source.get('sha256')
                or source.get('paired_sha256') != (self.pair_source.get('sha256') if self.pair_source else None)
                or (self.pair_path and not Path(self.pair_path).is_file())
                or run.get('chat_id') not in {c['id'] for c in self.source.get('chats', [])}):
                return {'error': 'Срез недоступен: выберите исходные файлы этого запуска.'}
            chat = next(c for c in self.source['chats'] if c['id'] == run['chat_id'])
            if author is not None and author not in {participant['id'] for participant in chat['participants']}:
                return {'error': 'Автор отсутствует в выбранном чате.'}
            args = (self.path, self.pair_path, self.source, self.pair_source, run['chat_id'],
                    self.chat_id_override, run['analysis_config'], author, month, force,
                    str(_PROJECT / 'data_local' / 'slice_cache'), run['lexical_snapshot'])
            self.slice = {'phase': 'calculating'}
            self.slice_run = run
            threading.Thread(target=self._run_slice, args=(run, args), daemon=True).start()
        return {'started': True}

    def _run_postgres_slice(self, run, author, month, force):
        try:
            metrics = None if force else self.repository.get_slice(run['run_id'], author, month)
            cache_hit = metrics is not None
            if metrics is None:
                messages = self.repository.load_messages(run['source_version_id'])
                config = _decode_config(run['analysis_config'])
                options = _snapshot_options(run['lexical_snapshot']) if run['lexical_snapshot'] else LexicalOptions()
                metrics = {key: _jsonable(value) for key, value in calculate_slices(messages, config, author_id=author, month=month, lexical_options=options).items()}
                self.repository.save_slice(run['run_id'], author, month, metrics)
            result = {'phase': 'completed', 'metrics': metrics, 'cache_hit': cache_hit}
        except Exception:
            result = {'phase': 'unavailable'}
        with self.lock:
            self.slice = result if self.current_run is run else {'phase': 'idle'}

    def _run_slice(self, run, args):
        context = multiprocessing.get_context('spawn')
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=_slice_in_process, args=(sender, *args), daemon=True)
        try:
            process.start()
            sender.close()
            status, result, cache_hit = receiver.recv()
            with self.lock:
                if self.current_run is run:
                    self.slice = {'phase': 'completed', 'metrics': result, 'cache_hit': cache_hit} if status == 'ok' else {'phase': 'unavailable'}
                else:
                    self.slice = {'phase': 'idle'}
        except (OSError, EOFError):
            with self.lock:
                self.slice = {'phase': 'unavailable'}
        finally:
            sender.close()
            receiver.close()
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join()

    def _check_cancel(self):
        if self.cancel_event.is_set():
            raise _JobCancelled()

    def _run_isolated(self, path, pair_path, source, pair_source, chat_id, config, media_hashes):
        settings = {'owner_id': config.owner_id, 'mode': config.mode, 'timezone': config.timezone,
                    'period_start': config.period_start.isoformat(), 'period_end': config.period_end.isoformat(),
                    'chat_id_override': self.chat_id_override, 'analysis_config': _encode_config(config),
                    'media_hashes': media_hashes, 'lexical_options': self.dictionary_snapshot['options'] if self.dictionary_snapshot else _encode_lexical(LexicalOptions())}
        context = multiprocessing.get_context('spawn')
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=_calculate_in_process,
            args=(sender, path, pair_path, source, pair_source, chat_id, settings), daemon=True)
        try:
            with self.lock:
                self._check_cancel()
                process.start()
                self.process = process
            sender.close()
            while not receiver.poll(.1):
                self._check_cancel()
                if not process.is_alive():
                    raise RuntimeError('calculation worker stopped')
            try:
                status, result = receiver.recv()
            except EOFError:
                self._check_cancel()
                raise RuntimeError('calculation worker stopped')
            self._check_cancel()
            if status != 'ok':
                raise RuntimeError('calculation failed')
            return result
        finally:
            sender.close()
            receiver.close()
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join()
            with self.lock:
                self.process = None

    def _calculate(self, path, pair_path, source, pair_source, chat_id, config, force=False):
        try:
            self._check_cancel()
            if inspect_source(path, chat_id_override=self.chat_id_override)['sha256'] != source['sha256']:
                raise ValueError('Проверьте выбранные файлы и повторите попытку.')
            if pair_path and inspect_source(pair_path, chat_id_override=self.chat_id_override)['sha256'] != pair_source['sha256']:
                raise ValueError('Проверьте выбранные файлы и повторите попытку.')
            if pair_path:
                raw_path, enriched_path = (pair_path, path) if _chat_enriched(source, chat_id) else (path, pair_path)
                messages = load_pair(raw_path, enriched_path, chat_id, chat_id_override=self.chat_id_override, timezone=config.timezone)
            else:
                messages = load_messages(path, chat_id, chat_id_override=self.chat_id_override, timezone=config.timezone)
            self._check_cancel()
            expected = {source['sha256']} | ({pair_source['sha256']} if pair_path else set())
            if any(not expected.issubset(set(message.source_refs)) for message in messages):
                raise ValueError('Проверьте выбранные файлы и повторите попытку.')
            quality = asr_coverage(AnalysisContext.from_messages(messages, config).messages)
            folder = _PROJECT / 'data_local'
            folder.mkdir(exist_ok=True)
            coverage = config.chat_coverage.get((None, str(chat_id)))
            if coverage is None:
                coverage = config.chat_coverage.get(str(chat_id))
            for source_path in ([pair_path, path] if pair_path else [path]):
                self._check_cancel()
                import_source(source_path, folder / 'core.sqlite3', chat_id, chat_id_override=self.chat_id_override, timezone=config.timezone, coverage=coverage)
            if inspect_source(path, chat_id_override=self.chat_id_override)['sha256'] != source['sha256'] or (pair_path and inspect_source(pair_path, chat_id_override=self.chat_id_override)['sha256'] != pair_source['sha256']):
                raise ValueError('Проверьте выбранные файлы и повторите попытку.')
            manifest = {'sources': [{'role': 'selected', 'sha256': source['sha256']}] + ([{'role': 'paired', 'sha256': pair_source['sha256']}] if pair_path else []), 'decisions': {'chat_id_override': self.chat_id_override}}
            roots = {source['sha256']: Path(path).parent}
            if pair_path:
                roots[pair_source['sha256']] = Path(pair_path).parent
            if self.media_root_explicit:
                roots = dict.fromkeys(roots, self.media_root)
            media_hashes = original_media_hashes(messages, roots)
            version = code_version()
            lexical_options = _snapshot_options(self.dictionary_snapshot) if self.dictionary_snapshot else LexicalOptions()
            cache_key = cache_fingerprint(source_manifest=manifest, account_id=None, chat_id=chat_id,
                config=config, lexical_options=lexical_options, code_version=version, registry_version=version,
                media_mode='verified', media_fingerprints=media_hashes, media_inventory_complete=True)
            cache_path = folder / 'cache' / (cache_key + '.json')
            with self.lock:
                self._check_cancel()
                self.job['phase'] = 'calculating'
                self.job['records'] = len(messages)
            normalized = None if force else load_cached_metrics(cache_path, cache_key)
            cache_hit = normalized is not None
            if normalized is None:
                normalized = self._run_isolated(path, pair_path, source, pair_source, chat_id, config, media_hashes)
            for key, value in normalized.items():
                value['name'] = self.catalog.get(key, {}).get('name', key)
                value['definition'] = self.catalog.get(key, {}).get('definition')
            manifest_sources = []
            for entry, manifest_path in ([(source, path), (pair_source, pair_path)] if pair_source else [(source, path)]):
                _, _, source_chats, observed_sha = _read(manifest_path)
                if observed_sha != entry['sha256']:
                    raise ValueError('Source changed during import')
                mapped = bool(self.chat_id_override and any(isinstance(c, dict) and c.get('id') in (None, '') for c in source_chats))
                manifest_sources.append(Source(sha256=entry['sha256'],
                    role='enriched' if _chat_enriched(entry, chat_id) else ('raw' if pair_source else 'unknown'),
                    account_namespace='local', chat_id=None if mapped else str(chat_id),
                    mapped_chat_id=str(chat_id) if mapped else None))
            source_manifest = Manifest(tuple(manifest_sources),
                tuple([Decision('selected', item.sha256, 'user_choice') for item in manifest_sources] +
                      [Decision('asr_preference', item.sha256) for item in manifest_sources if item.role == 'enriched']),
                config.period_start.isoformat(), config.period_end.isoformat(), 'manifest-1.0').to_dict()
            status_counts = {}
            for metric in normalized.values():
                status = metric.get('status', 'unknown')
                status_counts[status] = status_counts.get(status, 0) + 1
            run_id = secrets.token_hex(16)
            declaration = (None if coverage is None else {'start': coverage.start.isoformat() if coverage.start else None,
                'end': coverage.end.isoformat() if coverage.end else None, 'complete': coverage.complete,
                'source': coverage.source})
            selected_chat = next((chat for chat in source['chats'] if chat['id'] == chat_id), {})
            run = {'schema_version': '0.1', 'run_id': run_id, 'generated_at': datetime.now().astimezone().isoformat(),
                   'source': {'sha256': source['sha256'], 'format': source['format'], 'paired_sha256': pair_source['sha256'] if pair_source else None,
                              'draft_namespace': (source['sha256'] if not pair_source or _chat_enriched(source, chat_id) else pair_source['sha256'])},
                   'chat_id': chat_id, 'owner_id': config.owner_id, 'mode': config.mode,
                   'participants': selected_chat.get('participants', []), 'title': selected_chat.get('name'),
                   'chat_type': selected_chat.get('type'), 'chat_username': selected_chat.get('username'),
                   'timezone': config.timezone, 'period_start': config.period_start.isoformat(),
                   'period_end': config.period_end.isoformat(), 'metrics': normalized,
                   'normative_documents': self.normative_documents, 'asr_coverage': quality,
                   'source_manifest': source_manifest, 'account_namespace': 'local',
                   'period': {'start': config.period_start.isoformat(), 'end': config.period_end.isoformat(), 'end_exclusive': True},
                   'coverage_declaration': declaration, 'status_counts': status_counts,
                   'errors': [key for key, value in normalized.items() if value.get('status') == 'error']}
            with self.lock:
                self._check_cancel()
                self.result = {'metrics': normalized, 'catalog': self.catalog, 'mode': config.mode, 'asr_coverage': quality, 'participants': run['participants']}
                self.current_run = run
                self.job['phase'] = 'saving'
                self.job['cache_hit'] = cache_hit
            if not cache_hit and all(value.get('status') != 'error' for value in normalized.values()):
                save_cached_metrics(cache_path, cache_key, normalized)
            folder = _PROJECT / 'output'
            folder.mkdir(exist_ok=True)
            files = write_exports(run, folder)
            run = {**run, 'analysis_config': _encode_config(config), 'lexical_snapshot': self.dictionary_snapshot}
            with self.lock:
                self.current_run = run
            private_dir = _PROJECT / 'data_local' / 'runs'
            private_dir.mkdir(parents=True, exist_ok=True)
            target = private_dir / f'run-{run_id}.json'
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=private_dir, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    json.dump(run, stream, ensure_ascii=False, allow_nan=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                except BaseException:
                    temporary.unlink(missing_ok=True)
                    raise
            try:
                os.link(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
            with self.lock:
                self.job['saved'] = [file.name for file in files]
                self.job['phase'] = 'completed'
                self.job['finished'] = time.time()
                self.job['_finished_clock'] = time.monotonic()
        except _JobCancelled:
            with self.lock:
                self.result = None
                self.current_run = None
                self.job['phase'] = 'cancelled'
                self.job['finished'] = time.time()
                self.job['_finished_clock'] = time.monotonic()
        except Exception as exc:
            with self.lock:
                if self.cancel_event.is_set():
                    self.result = None
                    self.current_run = None
                    self.job['phase'] = 'cancelled'
                    self.job['finished'] = time.time()
                    self.job['_finished_clock'] = time.monotonic()
                    return
                self.job['phase'] = 'failed'
                self.job['finished'] = time.time()
                self.job['_finished_clock'] = time.monotonic()
                self.job['error_code'], self.job['error'] = _safe_job_error(exc)

    def state(self):
        if self.repository and self.job.get('id'):
            job = self.repository.get_job(self.job['id'])
            if job:
                self.job = {'id': job['id'], 'phase': job['phase'], 'run_id': job.get('run_id'), 'progress': job.get('progress'), 'error': job.get('error_code')}
        if self.repository and self.job.get('phase') == 'completed' and self.job.get('run_id') and not self.current_run:
            self.open_run({'run_id': self.job['run_id']})
        semantic = self.semantic_state()
        with self.lock:
            result = self.result
            if result:
                metrics = {}
                for metric_id, metric in result['metrics'].items():
                    if metric_id not in METRIC_DEFINITIONS:
                        continue
                    item = dict(metric)
                    refs = item.pop('evidence', [])
                    item['evidence_count'] = len(refs) if isinstance(refs, list) else 0
                    metrics[metric_id] = item
                result = {**result, 'metrics': metrics}
            job = dict(self.job)
            start_clock = job.pop('_started_clock', None)
            finish_clock = job.pop('_finished_clock', None)
            if isinstance(start_clock, (int, float)):
                job['elapsed_seconds'] = max(0, round((finish_clock if finish_clock is not None else time.monotonic()) - start_clock, 1))
            return {'source': self.source, 'pair_source': self.pair_source, 'job': job, 'result': result,
                    'dictionary_selected': self.dictionary_snapshot is not None, 'container_mode': bool(os.environ.get('TW_IMPORT_ROOT')), 'semantic': semantic}


def create_server(app, port=8765):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'TelegramWrapped'

        def log_message(self, fmt, *args):
            pass

        def _host_ok(self):
            port = self.server.server_address[1]
            host = self.headers.get('Host', '').lower()
            if os.environ.get('TW_BIND_HOST') == '0.0.0.0':
                return bool(re.fullmatch(r'(?:127\.0\.0\.1|localhost):(?:[1-9][0-9]{0,4})', host)) and int(host.rsplit(':', 1)[1]) <= 65535
            return host in {f'127.0.0.1:{port}', f'localhost:{port}'}

        def _send(self, code, body, mime='application/json; charset=utf-8', *, filename=None):
            if isinstance(body, str):
                body = body.encode('utf-8')
            try:
                self.send_response(code)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                if filename:
                    self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
                policy = "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
                if os.environ.get('TW_IMPORT_ROOT'):
                    policy += "; connect-src 'self' http://127.0.0.1:8767"
                self.send_header('Content-Security-Policy', policy)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, '{}')
            path = urlsplit(self.path).path
            if path == '/healthz':
                try:
                    if app.repository is not None:
                        with app.repository._connect() as db:
                            db.execute('SELECT 1').fetchone()
                    return self._send(200, '{"status":"ready"}')
                except Exception:
                    return self._send(503, '{"status":"unavailable"}')
            if path == '/favicon.ico':
                return self._send(204, b'', 'image/x-icon')
            if path == '/':
                html = (_UI / 'index.html').read_text(encoding='utf-8').replace('__SESSION_TOKEN__', app.token)
                return self._send(200, html, 'text/html; charset=utf-8')
            if path in ('/app.js', '/metric-presentation.js', '/style.css', '/lottie-light-canvas-5.13.0.min.js', '/LOTTIE_LICENSE.txt'):
                mime = {'.js': 'text/javascript', '.css': 'text/css', '.txt': 'text/plain'}[Path(path).suffix]
                return self._send(200, (_UI / path[1:]).read_bytes(), mime + '; charset=utf-8')
            if path.startswith('/api/media/'):
                token = path.removeprefix('/api/media/')
                entry = app.media_tokens.get(token)
                if not entry or entry[2] is not app.current_run:
                    return self._send(404, '{}')
                try:
                    media = resolve_media(entry[0], entry[1])
                    mime = _MEDIA_TYPES[media.suffix.lower()]
                    size = media.stat().st_size
                    start, end = 0, size - 1
                    range_header = self.headers.get('Range')
                    if range_header:
                        match = re.fullmatch(r'bytes=(\d*)-(\d*)', range_header)
                        if not match or not any(match.groups()) or not size:
                            return self._send(416, '')
                        if match.group(1):
                            start = int(match.group(1))
                            if match.group(2): end = min(int(match.group(2)), end)
                        else:
                            start = max(0, size - int(match.group(2)))
                        if start > end:
                            return self._send(416, '')
                    with media.open('rb') as stream:
                        stream.seek(start)
                        self.send_response(206 if range_header else 200)
                        self.send_header('Content-Type', mime)
                        self.send_header('Content-Length', str(max(0, end - start + 1)))
                        self.send_header('Accept-Ranges', 'bytes')
                        self.send_header('Cache-Control', 'no-store')
                        self.send_header('X-Content-Type-Options', 'nosniff')
                        if range_header: self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                        self.end_headers()
                        remaining = max(0, end - start + 1)
                        while remaining:
                            chunk = stream.read(min(65536, remaining))
                            if not chunk: break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    return
                except (OSError, ValueError, KeyError):
                    return self._send(404, '{}')
            if path == '/api/comparisons':
                try:
                    rows = app.repository.list_comparisons() if app.repository else []
                    return self._send(200, json.dumps({'comparisons': _jsonable(rows)}, ensure_ascii=False))
                except Exception:
                    return self._send(503, '{"error":"unavailable"}')
            if path == '/api/history':
                try:
                    params = parse_qs(urlsplit(self.path).query)
                    filters = {}
                    if app.repository:
                        filters = {'limit': min(100, max(1, int(params.get('limit', ['25'])[0]))), 'offset': max(0, int(params.get('offset', ['0'])[0])),
                                   'query': params.get('query', [None])[0] or None, 'status': params.get('status', [None])[0] or None,
                                   'period_start': params.get('period_start', [None])[0] or None,
                                   'period_end': params.get('period_end', [None])[0] or None,
                                   'sort': params.get('sort', ['newest'])[0]}
                    return self._send(200, json.dumps({'runs': _jsonable(app.history(grouped=app.repository is None, **filters)),
                                                       'comparison_available': app.repository is not None}, ensure_ascii=False))
                except Exception:
                    return self._send(503, '{"error":"unavailable"}')
            if path == '/api/candidates':
                return self._send(200, json.dumps(app.candidate_state(), ensure_ascii=False))
            if path == '/api/slice':
                return self._send(200, json.dumps(app.slice_state(), ensure_ascii=False, allow_nan=False))
            if path == '/api/state':
                try:
                    return self._send(200, json.dumps(app.state(), ensure_ascii=False, allow_nan=False))
                except Exception:
                    return self._send(503, '{"error":"unavailable"}')
            return self._send(404, '{}')

        def do_POST(self):
            if not self._host_ok():
                self._discard_rejected_body()
                return self._send(403, '{}')
            origin = self.headers.get('Origin', '')
            if origin != f'http://{self.headers.get("Host")}' or not secrets.compare_digest(self.headers.get('X-Session-Token', ''), app.token):
                self._discard_rejected_body()
                return self._send(403, '{}')
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length < 0 or length > 65536 or self.headers.get_content_type() != 'application/json':
                    return self._send(400, '{}')
                data = json.loads(self.rfile.read(length) or b'{}')
                if not isinstance(data, dict):
                    return self._send(400, '{}')
                if self.path == '/api/browse':
                    response = app.browse(data)
                elif self.path == '/api/comparison':
                    response = app.compare(data)
                elif self.path == '/api/comparison/evidence':
                    response = app.comparison_evidence(data)
                elif self.path == '/api/comparison/export':
                    comparison_id = data.get('id', '')
                    snapshot = app.repository.get_comparison(comparison_id) if app.repository and isinstance(comparison_id, str) and re.fullmatch(r'[0-9a-f]{32}', comparison_id) else None
                    if snapshot:
                        from .core.comparison import comparison_html
                        response = {'snapshot': snapshot, 'html': comparison_html(snapshot)}
                    else:
                        response = {'error': '\u0414\u0430\u043d\u043d\u044b\u0435 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u044b.'}
                elif self.path == '/api/comparison/open':
                    response = app.open_comparison(data)
                elif self.path == '/api/select':
                    response = app.select(data)
                elif self.path == '/api/media-root':
                    response = app.select_media_root(data)
                elif self.path == '/api/select-pair':
                    response = app.select_pair()
                elif self.path == '/api/dictionary':
                    response = app.select_dictionary()
                elif self.path == '/api/dictionary/clear':
                    response = app.clear_dictionary()
                elif self.path == '/api/candidates/search':
                    response = app.find_candidates(data)
                elif self.path == '/api/candidates/select':
                    response = app.choose_candidate(data)
                elif self.path == '/api/clear-pair':
                    response = app.clear_pair()
                elif self.path == '/api/open':
                    response = app.open_run(data)
                elif self.path == '/api/calendar':
                    response = app.calendar(data)
                elif self.path == '/api/calendar/evidence':
                    response = app.calendar_evidence(data)
                elif self.path in ('/api/history/export', '/api/run/export'):
                    active_only = self.path == '/api/run/export'
                    response = app.export_history(data, active_only=active_only)
                    if 'report' in response:
                        return self._send(200, response['report'], filename=(
                            'telegram-wrapped-chat.json' if active_only else 'telegram-wrapped-history.json'))
                elif self.path == '/api/evidence':
                    response = app.evidence(data)
                elif self.path == '/api/media/gallery':
                    response = app.media_gallery(data)
                elif self.path == '/api/export':
                    response = app.export(data)
                elif self.path == '/api/draft':
                    response = app.draft(data)
                elif self.path == '/api/slice':
                    response = app.start_slice(data)
                elif self.path == '/api/start':
                    response = app.start(data)
                elif self.path == '/api/semantic/start':
                    response = app.semantic_start(data)
                elif self.path == '/api/semantic/control':
                    response = app.semantic_control(data)
                elif self.path == '/api/retry':
                    response = app.retry()
                elif self.path == '/api/cancel':
                    response = app.cancel()
                else:
                    return self._send(404, '{}')
                return self._send(200, json.dumps(response, ensure_ascii=False, allow_nan=False))
            except Exception:
                return self._send(400, '{"error":"Некорректный запрос."}')

        def _discard_rejected_body(self):
            # Avoid a TCP reset when a rejected request's small body arrives
            # just after its headers. Never wait indefinitely or accept large bodies.
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if 0 < length <= 65536 and not self.headers.get('Transfer-Encoding'):
                    previous = self.connection.gettimeout()
                    self.connection.settimeout(1.0)
                    try:
                        self.rfile.read(length)
                    finally:
                        self.connection.settimeout(previous)
            except (OSError, ValueError):
                pass

    host = '0.0.0.0' if os.environ.get('TW_BIND_HOST') == '0.0.0.0' else '127.0.0.1'
    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description='Локальная аналитическая панель')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if not os.environ.get('TW_DATABASE_URL', '').strip():
        raise SystemExit('TW_DATABASE_URL is required for the local UI')
    server = create_server(LocalApplication(), args.port)
    url = f'http://127.0.0.1:{server.server_address[1]}/'
    print(f'Локальная панель: {url} (остановка: Ctrl+C)', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

