"""Explicit PostgreSQL analysis queue and offline worker."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..analytics.models import AnalysisConfig, CoverageWindow
from ..analytics.lexical import LexicalOptions
from .cache import cache_fingerprint, code_version, plain_result
from .local_paths import resolve_source
from .sources import inspect_source, load_messages, load_pair
from .media import original_media_hashes, with_original_media_hashes
from .runner import run_analysis


def _encode_config(config):
    windows = []
    for key, window in config.chat_coverage.items():
        pair = isinstance(key, tuple)
        windows.append({'key_kind': 'account_chat' if pair else 'chat', 'account_id': key[0] if pair else None,
                        'chat_id': key[1] if pair else key, 'start': window.start.isoformat() if window.start else None,
                        'end': window.end.isoformat() if window.end else None, 'source': window.source, 'complete': window.complete})
    return {'schema_version': 1, 'timezone': config.timezone, 'period_start': config.period_start.isoformat(),
            'period_end': config.period_end.isoformat(), 'gap_seconds': config.gap_seconds,
            'long_gap_seconds': config.long_gap_seconds, 'owner_id': config.owner_id, 'mode': config.mode, 'chat_coverage': windows}


def _decode_config(data):
    windows = {}
    for item in data['chat_coverage']:
        key = (item['account_id'], item['chat_id']) if item['key_kind'] == 'account_chat' else item['chat_id']
        windows[key] = CoverageWindow(start=datetime.fromisoformat(item['start']) if item['start'] else None,
            end=datetime.fromisoformat(item['end']) if item['end'] else None, source=item['source'], complete=item['complete'])
    return AnalysisConfig(timezone=data['timezone'], period_start=datetime.fromisoformat(data['period_start']),
        period_end=datetime.fromisoformat(data['period_end']), gap_seconds=data['gap_seconds'],
        long_gap_seconds=data['long_gap_seconds'], owner_id=data['owner_id'], mode=data['mode'], chat_coverage=windows)


def _lexical(options):
    from collections.abc import Mapping
    return {f.name: sorted(v) if isinstance(v, frozenset) else dict(v) if isinstance(v, Mapping) else v
            for f in dataclasses.fields(options) for v in [getattr(options, f.name)]}


def _decode_lexical(data):
    defaults = LexicalOptions()
    if set(data) != {f.name for f in dataclasses.fields(defaults)}:
        raise ValueError('invalid_lexical_snapshot')
    return LexicalOptions(**{k: frozenset(v) if isinstance(getattr(defaults, k), frozenset) else v for k, v in data.items()})


def build_job_payload(root, source, chat_id, config, *, enriched=None, account_namespace='local', chat_id_override=None, lexical_options=None):
    options = lexical_options or LexicalOptions()
    if not account_namespace or not config.owner_id:
        raise ValueError('invalid_scope')
    paths = [source] + ([enriched] if enriched else [])
    infos = [inspect_source(resolve_source(root, p), account_id=account_namespace, chat_id_override=chat_id_override) for p in paths]
    if enriched:
        flags = [next((bool(c['asr_present']) for c in info['chats'] if c['id'] == str(chat_id)), None) for info in infos]
        if flags == [True, False]:
            paths.reverse(); infos.reverse()
        elif flags != [False, True]:
            raise ValueError('ambiguous_source_roles')
    chat = next((c for c in infos[0]['chats'] if c['id'] == str(chat_id)), None)
    if not chat or config.owner_id not in {p['id'] for p in chat['participants']}:
        raise ValueError('invalid_scope')
    entries = [{'path': Path(p).as_posix(), 'sha256': info['sha256'],
                'role': ('raw' if enriched else 'enriched' if chat['asr_present'] else 'unknown') if i == 0 else 'enriched'}
               for i, (p, info) in enumerate(zip(paths, infos))]
    manifest = {'sources': [{'role': e['role'], 'sha256': e['sha256']} for e in entries], 'decisions': {'chat_id_override': chat_id_override}}
    version = code_version()
    fingerprint = cache_fingerprint(source_manifest=manifest, account_id=account_namespace, chat_id=str(chat_id),
        config=config, lexical_options=options, code_version=version, registry_version=version,
        media_mode='unhashed', media_fingerprints={}, media_inventory_complete=True)
    encoded = _lexical(options)
    digest = hashlib.sha256(json.dumps(encoded, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    return fingerprint, {'schema_version': 1, 'sources': entries, 'manifest': manifest, 'account_namespace': account_namespace,
        'chat_id': str(chat_id), 'chat_id_override': chat_id_override, 'analysis_config': _encode_config(config),
        'lexical_snapshot': {'schema_version': 1, 'sha256': digest, 'options_sha256': digest, 'options': encoded},
        'code_version': version, 'registry_version': version}


def enqueue_analysis(repository, root, source, chat_id, config, *, enriched=None, account_namespace='local', chat_id_override=None, lexical_options=None, force=False):
    fingerprint, payload = build_job_payload(root, source, chat_id, config, enriched=enriched, account_namespace=account_namespace,
        chat_id_override=chat_id_override, lexical_options=lexical_options)
    return repository.enqueue(fingerprint, payload, force=force)


def process_job(repository, job, worker_id, root, *, output_dir=None):
    """Execute one claimed job; cancellation or lost leases prevent completion."""
    payload = job['payload']
    token = job['lease_token']
    stop = threading.Event()
    lost = threading.Event()
    state = ['importing', 0.05]
    def update(phase, progress, error_code=None):
        state[:] = [phase, progress]
        return repository.update_job(job['id'], worker_id, phase, progress, lease_token=token, error_code=error_code)
    def heartbeat():
        while not stop.wait(30):
            try:
                repository.update_job(job['id'], worker_id, state[0], state[1], lease_token=token)
            except Exception:
                lost.set()
                return
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        update('importing', 0.05)
        entries = payload['sources']
        config = _decode_config(payload['analysis_config'])
        snapshot = payload['lexical_snapshot']
        digest = hashlib.sha256(json.dumps(snapshot['options'], sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        if digest != snapshot['options_sha256'] or payload['code_version'] != code_version():
            raise ValueError('invalid_job')
        lexical = _decode_lexical(snapshot['options'])
        expected_key = cache_fingerprint(source_manifest=payload['manifest'], account_id=payload['account_namespace'],
            chat_id=payload['chat_id'], config=config, lexical_options=lexical, code_version=payload['code_version'],
            registry_version=payload['registry_version'], media_mode='unhashed', media_fingerprints={}, media_inventory_complete=True)
        if expected_key != job['fingerprint'] or payload['manifest']['sources'] != [{'role': e['role'], 'sha256': e['sha256']} for e in entries]:
            raise ValueError('invalid_job')
        paths = [resolve_source(root, entry['path']) for entry in entries]
        def verify():
            for entry in entries:
                path = resolve_source(root, entry['path'])
                if hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                    raise ValueError('source_changed')
        verify()
        source_fingerprint = hashlib.sha256(json.dumps({'manifest': payload['manifest'], 'timezone': config.timezone,
            'parser_version': payload['code_version']}, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        source_id = repository.find_import(payload['account_namespace'], payload['chat_id'], source_fingerprint)
        if source_id is not None:
            source = repository.get_import(source_id)
            if source.get('fingerprint') != source_fingerprint or source.get('manifest') != payload['manifest']:
                raise ValueError('invalid_job')
            messages = repository.load_messages(source_id)
            chat = {'name': source['title'], 'type': source['type'], 'participants': source['participants'],
                    'username': source.get('username')}
            info = {'format': source['format']}
        else:
            kwargs = {'account_id': payload['account_namespace'], 'chat_id_override': payload['chat_id_override'], 'timezone': config.timezone}
            messages = load_pair(paths[0], paths[1], payload['chat_id'], **kwargs) if len(paths) == 2 else load_messages(paths[0], payload['chat_id'], **kwargs)
            info = inspect_source(paths[0], account_id=payload['account_namespace'], chat_id_override=payload['chat_id_override'])
            chat = next(c for c in info['chats'] if c['id'] == payload['chat_id'])
            source = {'fingerprint': source_fingerprint, 'manifest': payload['manifest'], 'sources': entries,
                      'title': chat['name'], 'type': chat['type'], 'participants': chat['participants'],
                      'username': chat.get('username'),
                      'coverage': {'status': 'unknown'}, 'format': info['format'], 'timezone': config.timezone,
                      'parser_version': payload['code_version']}
            source_id = repository.save_import(account_namespace=payload['account_namespace'], chat_id=payload['chat_id'],
                                                fingerprint=source_fingerprint, source=source, messages=messages)
        verify()
        if any(m.key.account_id != payload['account_namespace'] or str(m.key.chat_id) != payload['chat_id'] or
               not {e['sha256'] for e in entries}.issubset(set(m.source_refs)) for m in messages):
            raise ValueError('invalid_job')
        update('analyzing', 0.3)
        roots = {entry['sha256']: path.parent for entry, path in zip(entries, paths)}
        messages = with_original_media_hashes(messages, original_media_hashes(messages, roots))
        metrics = plain_result(run_analysis(messages, config, lexical_options=lexical))
        from .catalog import load_catalog, load_documents
        documents = load_documents()
        catalog = load_catalog(documents=documents)
        metrics = {k: {**v, 'name': catalog[k]['name'], 'definition': catalog[k]['definition']} for k, v in metrics.items()}
        from .comparison import comparison_features
        features = comparison_features(messages, config, lexical, metrics)
        from ..analytics.context import AnalysisContext
        from .coverage import asr_coverage
        context = AnalysisContext.from_messages(messages, config)
        coverage = config.chat_coverage.get((payload['account_namespace'], payload['chat_id']), config.chat_coverage.get(payload['chat_id']))
        declaration = plain_result(coverage) if coverage else None
        run = {'source_version_id': source_id, 'source_fingerprint': source_fingerprint,
               'coverage_declaration': declaration, 'effective_coverage': plain_result(context.coverage),
               'method_version': payload['registry_version'], 'dictionary_hash': digest,
               'schema_version': '0.1', 'run_id': uuid.uuid4().hex, 'generated_at': datetime.now().astimezone().isoformat(),
               'source': {'sha256': entries[0]['sha256'], 'format': info['format'], 'paired_sha256': entries[1]['sha256'] if len(entries) == 2 else None,
                          'draft_namespace': entries[-1]['sha256']}, 'source_manifest': payload['manifest'],
               'chat_id': payload['chat_id'], 'title': chat['name'], 'owner_id': config.owner_id, 'mode': config.mode,
               'account_namespace': payload['account_namespace'], 'participants': chat['participants'], 'timezone': config.timezone,
               'period_start': config.period_start.isoformat(), 'period_end': config.period_end.isoformat(),
               'period': {'start': config.period_start.isoformat(), 'end': config.period_end.isoformat(), 'end_exclusive': True},
               'metrics': metrics, 'analysis_config': payload['analysis_config'], 'lexical_snapshot': payload['lexical_snapshot'],
               'normative_documents': {k: {'sha256': v['sha256']} for k, v in documents.items()},
               'asr_coverage': asr_coverage(AnalysisContext.from_messages(messages, config).messages),
               'status_counts': dict(Counter(m['status'] for m in metrics.values())),
               'errors': [k for k, m in metrics.items() if m['status'] == 'error'],
               'code_version': payload['code_version'], 'registry_version': payload['registry_version']}
        if lost.is_set():
            raise ValueError('lease_lost')
        update('saving', 0.9)
        repository.complete(job['id'], worker_id, source_id, run, features, lease_token=token)
        if output_dir:
            try:
                from ..report_export import write_exports
                write_exports(run, Path(output_dir))
            except (OSError, ValueError):
                pass
        return True
    except Exception as exc:
        code = str(exc) if str(exc) in ('source_changed', 'invalid_job') else 'analysis_failed'
        try:
            update('failed', state[1], code)
        except Exception:
            pass
        return False
    finally:
        stop.set()
        thread.join()


def main():
    from .postgres import Repository
    root = os.environ.get('TW_IMPORT_ROOT')
    if not root or not os.environ.get('TW_DATABASE_URL'):
        raise SystemExit('TW_IMPORT_ROOT and TW_DATABASE_URL are required')
    repository = Repository()
    worker_id = uuid.uuid4().hex
    try:
        while True:
            repository.recover_jobs()
            job = repository.claim(worker_id)
            if job:
                process_job(repository, job, worker_id, root, output_dir=os.environ.get('TW_OUTPUT_DIR'))
            else:
                time.sleep(1)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
