from telegram_wrapped.core.batch import submit


def test_partial_submission_continues_and_reports_safe_status(tmp_path, monkeypatch):
    from telegram_wrapped.core import batch
    calls = []
    def enqueue(repo, root, source, chat_id, config, **kwargs):
        calls.append(source)
        if source == 'bad.json': raise ValueError('private detail')
        return {'id': 'job', 'phase': 'queued'}
    monkeypatch.setattr(batch, 'enqueue_analysis', enqueue)
    manifest = {'entries': [{'source': 'bad.json', 'chat_id': '1', 'owner_id': 'a'}, {'source': 'good.json', 'chat_id': '2', 'owner_id': 'b'}]}
    state, results = submit(object(), tmp_path, manifest, {})
    assert calls == ['bad.json', 'good.json']
    assert results == [{'index': 1, 'status': 'error', 'error_code': 'submission_failed'}, {'index': 2, 'status': 'queued'}]
    assert state['2']['id'] == 'job'


def test_retry_only_failed_and_submits_unprocessed(tmp_path, monkeypatch):
    from telegram_wrapped.core import batch
    class Repo:
        def get_job(self, job_id): return {'id': job_id, 'phase': 'failed' if job_id == 'failed' else 'completed'}
        def retry_job(self, job_id): return {'id': 'new', 'phase': 'queued'}
    submitted = []
    def enqueue(repo, root, source, chat_id, config, **kwargs):
        submitted.append(source)
        return {'id': 'third', 'phase': 'queued'}
    monkeypatch.setattr(batch, 'enqueue_analysis', enqueue)
    entries = [{'source': str(i), 'chat_id': str(i), 'owner_id': 'a'} for i in range(3)]
    state, results = submit(Repo(), tmp_path, {'entries': entries}, {'1': {'id': 'done'}, '2': {'id': 'failed'}}, retry=True)
    assert [r['status'] for r in results] == ['completed', 'queued', 'queued']
    assert state['2']['id'] == 'new' and submitted == ['2']


def test_submission_failure_persists_and_later_succeeds(tmp_path, monkeypatch):
    from telegram_wrapped.core import batch
    def enqueue(repo, root, source, chat_id, config, **kwargs):
        if not (root / source).exists(): raise FileNotFoundError()
        return {'id': 'job', 'phase': 'queued'}
    monkeypatch.setattr(batch, 'enqueue_analysis', enqueue)
    manifest = {'entries': [{'source': 'later.json', 'chat_id': '1', 'owner_id': 'a'}]}
    snapshots = []
    state, result = submit(object(), tmp_path, manifest, {}, persist=lambda s: snapshots.append(dict(s)))
    assert snapshots[-1]['1'] == {'phase': 'error', 'error_code': 'submission_failed'}
    state, result = submit(object(), tmp_path, manifest, state)
    assert result[0]['error_code'] == 'submission_failed'
    (tmp_path / 'later.json').write_text('{}')
    state, result = submit(object(), tmp_path, manifest, state, retry=True)
    assert result == [{'index': 1, 'status': 'queued'}]


def test_status_displays_persisted_submission_error(tmp_path, monkeypatch, capsys):
    import json, sys, types
    from telegram_wrapped.core.batch import main
    root = tmp_path / 'root'; root.mkdir()
    data = tmp_path / 'data'; data.mkdir()
    (root / 'batch.json').write_text(json.dumps({'entries': [{'source': 'missing.json', 'chat_id': '1', 'owner_id': 'a'}]}))
    monkeypatch.setenv('TW_IMPORT_ROOT', str(root)); monkeypatch.setenv('TW_DATA_DIR', str(data)); monkeypatch.setenv('TW_DATABASE_URL', 'unused')
    monkeypatch.setitem(sys.modules, 'telegram_wrapped.core.postgres', types.SimpleNamespace(Repository=lambda: object()))
    assert main(['submit', 'batch.json']) == 0
    capsys.readouterr()
    assert main(['status', 'batch.json']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['entries'] == [{'index': 1, 'status': 'error', 'error_code': 'submission_failed'}]
