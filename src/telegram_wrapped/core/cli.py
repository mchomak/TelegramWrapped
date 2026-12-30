"""Explicit, offline command-line analysis of one selected Telegram export.

The output folder contains private reports and a private cache with full metric
results. A user-selected folder outside this repository may not be protected by
its .gitignore; the owner must ensure these files are excluded from any Git repo.
Source hashes are rechecked after import, but no atomic filesystem snapshot is
claimed if another process modifies a source concurrently.
"""
from __future__ import annotations
import argparse
import dataclasses
import hashlib
import json
import os
import tempfile
import uuid
from collections import Counter
from collections.abc import Mapping
from enum import Enum
from datetime import date, datetime
from pathlib import Path
from ..analytics.models import AnalysisConfig
from ..analytics.lexical import LexicalOptions
from ..analytics.registry import METRIC_DEFINITIONS
from .cache import cache_fingerprint, plain_result, code_version, load_cached_metrics, save_cached_metrics
from ..report_export import write_exports
from .sources import inspect_source, load_messages, load_pair
from .runner import run_analysis
from .dictionaries import load_lexical_options
from .catalog import load_catalog, load_documents
from .manifest import Source, Decision, Manifest



def main(argv=None):
    parser = argparse.ArgumentParser(description='Локальный расчёт одной выбранной выгрузки')
    parser.add_argument('source', help='JSON; при --enriched это исходный raw')
    parser.add_argument('--enriched', help='явно выбранный enriched JSON для проверки пары')
    parser.add_argument('--chat-id', required=True)
    parser.add_argument('--chat-id-override', help='explicit mapping when the source chat ID is absent')
    parser.add_argument('--owner-id', required=True)
    parser.add_argument('--mode', choices=('written', 'spoken', 'combined'), default='combined')
    parser.add_argument('--output', required=True, help='существующая приватная папка')
    parser.add_argument('--timezone', default='Europe/Moscow', help='IANA timezone')
    parser.add_argument('--start', default='2025-12-01T00:00:00+03:00', help='inclusive ISO boundary with UTC offset')
    parser.add_argument('--end', default='2027-01-01T00:00:00+03:00', help='exclusive ISO boundary with UTC offset')
    parser.add_argument('--force', action='store_true', help='принудительно пересчитать результат')
    parser.add_argument('--dictionaries', help='локальный JSON-файл словарей')
    args = parser.parse_args(argv)
    try:
        start = datetime.fromisoformat(args.start.replace('Z', '+00:00'))
        end = datetime.fromisoformat(args.end.replace('Z', '+00:00'))
        config = AnalysisConfig(owner_id=args.owner_id, mode=args.mode, timezone=args.timezone, period_start=start, period_end=end)
        if os.environ.get('TW_DATABASE_URL'):
            from .postgres import Repository
            from .worker import enqueue_analysis
            root = os.environ.get('TW_IMPORT_ROOT')
            if not root:
                raise ValueError('TW_IMPORT_ROOT is required')
            lexical_options = load_lexical_options(args.dictionaries) if args.dictionaries else LexicalOptions()
            job = enqueue_analysis(Repository(), root, args.source, args.chat_id, config,
                enriched=args.enriched, chat_id_override=args.chat_id_override,
                lexical_options=lexical_options, force=args.force)
            print('Job:', job.get('id') or job.get('run_id'), job['phase'])
            return 0
        info = inspect_source(args.source, chat_id_override=args.chat_id_override)
        chat = next((c for c in info['chats'] if c['id'] == args.chat_id), None)
        if not chat or args.owner_id not in {p['id'] for p in chat['participants']}:
            raise ValueError('Выберите существующий чат и стабильный ID владельца из участников')
        if not Path(args.output).is_dir():
            raise ValueError('output directory must exist')
        paired = inspect_source(args.enriched, chat_id_override=args.chat_id_override) if args.enriched else None
        source_role = 'raw' if paired else ('enriched' if chat['asr_present'] else 'unknown')
        manifest = {'sources': [{'role': source_role, 'sha256': info['sha256']}] + ([{'role': 'enriched', 'sha256': paired['sha256']}] if paired else []), 'decisions': {'chat_id_override': args.chat_id_override}}
        lexical_options = load_lexical_options(args.dictionaries) if args.dictionaries else LexicalOptions()
        version = code_version()
        key = cache_fingerprint(source_manifest=manifest, account_id=None, chat_id=args.chat_id, config=config,
                                lexical_options=lexical_options, code_version=version, registry_version=version,
                                media_mode='unhashed', media_fingerprints={}, media_inventory_complete=True)
        cache_path = Path(args.output) / '.telegram-wrapped-cache' / (key + '.json')
        metrics = None if args.force else load_cached_metrics(cache_path, key)
        messages = (load_pair(args.source, args.enriched, args.chat_id, chat_id_override=args.chat_id_override, timezone=args.timezone) if args.enriched
                    else load_messages(args.source, args.chat_id, chat_id_override=args.chat_id_override, timezone=args.timezone))
        expected = {info['sha256']} | ({paired['sha256']} if paired else set())
        if (inspect_source(args.source, chat_id_override=args.chat_id_override)['sha256'] != info['sha256']
                or (paired and inspect_source(args.enriched, chat_id_override=args.chat_id_override)['sha256'] != paired['sha256'])
                or any(not expected.issubset(set(m.source_refs)) for m in messages)):
            raise ValueError('source changed during import')
        # "local" is an application namespace, not proof of Telegram account identity.
        mapped = args.chat_id_override
        manifest_sources = [Source(info['sha256'], source_role, 'local', None if mapped else args.chat_id, mapped)]
        if paired:
            manifest_sources.append(Source(paired['sha256'], 'enriched', 'local', None if mapped else args.chat_id, mapped))
        decisions = [Decision('selected', item.sha256) for item in manifest_sources]
        decisions.extend(Decision('asr_preference', item.sha256) for item in manifest_sources if item.role == 'enriched')
        source_manifest = Manifest(tuple(manifest_sources), tuple(decisions), start.isoformat(), end.isoformat(), '1').to_dict()
        if metrics is None:
            metrics = plain_result(run_analysis(messages, config, lexical_options=lexical_options))
            if all(m.get('status') != 'error' for m in metrics.values()):
                save_cached_metrics(cache_path, key, metrics)
        documents = load_documents()
        catalog = load_catalog(documents=documents)
        metrics = {k: {**v, 'name': catalog[k]['name'], 'definition': catalog[k]['definition']} for k, v in metrics.items()}
        run = {'normative_documents': {k: {'sha256': v['sha256']} for k, v in documents.items()}, 'schema_version': '0.1', 'generated_at': datetime.now().astimezone().isoformat(),
               'source': {'sha256': info['sha256'], 'format': info['format']},
               'chat_id': args.chat_id, 'owner_id': args.owner_id, 'mode': args.mode, 'metrics': metrics,
               'timezone': args.timezone, 'period': {'start': start.isoformat(), 'end': end.isoformat(), 'end_exclusive': True}}
        run.update({'run_id': uuid.uuid4().hex,
                    'account': {'namespace': 'local', 'identity_verified': False},
                    'coverage': {'status': 'unknown', 'start': None, 'end': None},
                    'status_counts': dict(sorted(Counter(m['status'] for m in metrics.values()).items())),
                    'errors': [{'metric_id': k, 'status': 'error'} for k, m in metrics.items() if m['status'] == 'error'],
                    'method_version': '1'})
        run['source_manifest'] = source_manifest
        if args.enriched:
            run['source']['enriched_sha256'] = inspect_source(args.enriched, chat_id_override=args.chat_id_override)['sha256']
        paths = write_exports(run, Path(args.output))
    except (ValueError, OSError) as exc:
        parser.exit(2, f'Не удалось выполнить расчёт: {type(exc).__name__}. Проверьте источник и параметры.\n')
    print('Сохранены:', *(p.name for p in paths))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

