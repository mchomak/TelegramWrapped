"""Owner-operated queue submission for an explicit local manifest."""
import argparse
import hashlib
import json
import os
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from ..analytics.models import AnalysisConfig, CoverageWindow
from .worker import enqueue_analysis
from .local_paths import resolve_source


def submit(repository, root, manifest, state, *, retry=False, persist=lambda state: None):
    entries = manifest.get('entries')
    if not isinstance(entries, list) or not entries:
        raise ValueError('invalid_manifest')
    common = manifest.get('analysis', {})
    if not isinstance(common, dict) or set(common) - {'timezone', 'mode', 'period_start', 'period_end'}:
        raise ValueError('invalid_manifest')
    results = []
    for index, entry in enumerate(entries, 1):
        key = str(index)
        try:
            if not isinstance(entry, dict) or set(entry) - {'source', 'enriched', 'chat_id', 'owner_id', 'account_namespace', 'chat_id_override', 'coverage'}:
                raise ValueError('invalid_entry')
            old = state.get(key)
            if old and old.get('id'):
                current = repository.get_job(old['id'])
                if current and retry and current['phase'] in ('failed', 'cancelled'):
                    current = repository.retry_job(old['id'])
                if current:
                    state[key] = {'id': current['id'], 'phase': current['phase']}
                    persist(state)
                    results.append({'index': index, 'status': current['phase']})
                    continue
            coverage = entry.get('coverage')
            window = {}
            if coverage is not None:
                if not isinstance(coverage, dict) or set(coverage) - {'start', 'end', 'source', 'complete'} or type(coverage.get('complete', False)) is not bool:
                    raise ValueError('invalid_coverage')
                window[str(entry['chat_id'])] = CoverageWindow(start=datetime.fromisoformat(coverage['start']) if coverage.get('start') else None,
                    end=datetime.fromisoformat(coverage['end']) if coverage.get('end') else None,
                    source=coverage.get('source'), complete=coverage.get('complete', False))
            options = {k: v for k, v in common.items() if k in ('timezone', 'mode')}
            for name in ('period_start', 'period_end'):
                if name in common: options[name] = datetime.fromisoformat(common[name])
            config = AnalysisConfig(owner_id=entry['owner_id'], chat_coverage=window, **options)
            job = enqueue_analysis(repository, root, entry['source'], str(entry['chat_id']), config,
                enriched=entry.get('enriched'), account_namespace=entry.get('account_namespace', 'local'),
                chat_id_override=entry.get('chat_id_override'))
            state[key] = {'id': job.get('id'), 'run_id': job.get('run_id'), 'phase': job['phase']}
            persist(state)
            results.append({'index': index, 'status': job['phase']})
        except (ValueError, KeyError, TypeError, OSError):
            state[key] = {'phase': 'error', 'error_code': 'submission_failed'}
            persist(state)
            results.append({'index': index, 'status': 'error', 'error_code': 'submission_failed'})
    return state, results


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('submit', 'retry', 'status'))
    parser.add_argument('manifest', help='JSON path relative to TW_IMPORT_ROOT')
    args = parser.parse_args(argv)
    root = os.environ.get('TW_IMPORT_ROOT')
    data_dir = os.environ.get('TW_DATA_DIR')
    if not root or not data_dir or not os.environ.get('TW_DATABASE_URL'):
        parser.exit(2, 'Missing required batch environment.\n')
    try:
        raw = resolve_source(root, args.manifest).read_bytes()
        manifest = json.loads(raw.decode('utf-8-sig'))
        digest = hashlib.sha256(raw).hexdigest()
        folder = Path(data_dir) / 'batch'; folder.mkdir(parents=True, exist_ok=True)
        target = folder / (digest + '.json')
        state = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
        def persist(value):
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=folder, delete=False) as stream:
                name = stream.name
                json.dump(value, stream); stream.flush(); os.fsync(stream.fileno())
            os.replace(name, target)
        from .postgres import Repository
        repo = Repository()
        if args.action == 'status':
            results = []
            for index, _ in enumerate(manifest['entries'], 1):
                item = state.get(str(index), {})
                job = repo.get_job(item['id']) if item.get('id') else None
                status = job['phase'] if job else item.get('phase', 'unprocessed')
                row = {'index': index, 'status': status}
                error_code = job.get('error_code') if job else item.get('error_code')
                if error_code: row['error_code'] = error_code
                results.append(row)
        else:
            state, results = submit(repo, root, manifest, state, retry=args.action == 'retry', persist=persist)
        print(json.dumps({'entries': results, 'counts': dict(Counter(r['status'] for r in results))}, ensure_ascii=False))
        return 0
    except (ValueError, KeyError, TypeError, OSError):
        parser.exit(2, 'Invalid batch manifest or state.\n')


if __name__ == '__main__':
    raise SystemExit(main())
