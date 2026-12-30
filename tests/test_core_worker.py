import json
import pytest
from telegram_wrapped.core.local_paths import resolve_source
from telegram_wrapped.core.worker import build_job_payload
from telegram_wrapped.analytics.models import AnalysisConfig


def test_source_guard_rejects_escape_and_symlink(tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    outside = tmp_path / 'outside.json'
    outside.write_text('{}')
    with pytest.raises(ValueError):
        resolve_source(root, '../outside.json')
    try:
        (root / 'link.json').symlink_to(outside)
    except OSError:
        pytest.skip('symlink creation unavailable')
    with pytest.raises(ValueError):
        resolve_source(root, 'link.json')


def test_payload_uses_relative_path_and_verified_preview(tmp_path):
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'text': 'hi'}]}))
    fingerprint, payload = build_job_payload(tmp_path, 'chat.json', '1', AnalysisConfig(owner_id='u'))
    assert len(fingerprint) == 64
    assert payload['sources'][0]['path'] == 'chat.json'
    assert len(payload['sources'][0]['sha256']) == 64
    assert payload['account_namespace'] == 'local'


def test_worker_rejects_changed_source_and_continues(tmp_path):
    from telegram_wrapped.core.worker import process_job
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'text': 'hi'}]}))
    fingerprint, payload = build_job_payload(tmp_path, 'chat.json', '1', AnalysisConfig(owner_id='u'))
    source.write_text('{}')
    class Repo:
        def __init__(self): self.states = []
        def update_job(self, job_id, worker_id, phase, progress, **kwargs): self.states.append((phase, kwargs.get('error_code')))
    repo = Repo()
    assert process_job(repo, {'id': 'job', 'lease_token': 'token', 'payload': payload, 'fingerprint': fingerprint}, 'worker', tmp_path) is False
    assert repo.states[-1] == ('failed', 'source_changed')


def test_worker_completes_normalized_snapshot(tmp_path, monkeypatch):
    import sys
    import types
    from telegram_wrapped.core.worker import process_job
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'date_unixtime': '1771400000', 'text': 'hi'}]}))
    fingerprint, payload = build_job_payload(tmp_path, 'chat.json', '1', AnalysisConfig(owner_id='u'))
    monkeypatch.setitem(sys.modules, 'telegram_wrapped.core.comparison', types.SimpleNamespace(comparison_features=lambda *args: {'feature': 1}))
    class Repo:
        def find_import(self, *args): return None
        def update_job(self, *args, **kwargs): pass
        def save_import(self, **kwargs):
            assert kwargs['messages'][0].key.account_id == 'local'
            return 9
        def complete(self, job_id, worker_id, source_id, run, features, **kwargs):
            assert source_id == 9 and len(run['metrics']) == 142
            assert run['analysis_config']['owner_id'] == 'u'
            assert features == {'feature': 1}
            self.run = run
    repo = Repo()
    assert process_job(repo, {'id': 'job', 'lease_token': 'token', 'payload': payload, 'fingerprint': fingerprint}, 'worker', tmp_path)
    assert len(repo.run['run_id']) == 32


def test_cli_with_database_enqueues_without_native_analysis(tmp_path, monkeypatch):
    from telegram_wrapped.core.cli import main
    import sys, types
    from telegram_wrapped.core import worker
    postgres = types.SimpleNamespace(Repository=lambda: object())
    monkeypatch.setitem(sys.modules, "telegram_wrapped.core.postgres", postgres)
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'text': 'hi'}]}))
    monkeypatch.setenv('TW_DATABASE_URL', 'postgresql://unused')
    monkeypatch.setenv('TW_IMPORT_ROOT', str(tmp_path))
    monkeypatch.setattr(postgres, 'Repository', lambda: object())
    captured = {}
    def enqueue(repo, root, source, chat_id, config, **kwargs):
        captured.update(root=root, source=source, chat_id=chat_id)
        return {'id': 'job', 'phase': 'queued'}
    monkeypatch.setattr(worker, 'enqueue_analysis', enqueue)
    assert main(['chat.json', '--chat-id', '1', '--owner-id', 'u', '--output', str(tmp_path)]) == 0
    assert captured['source'] == 'chat.json'


def test_worker_rejects_tampered_lexical_snapshot(tmp_path):
    from telegram_wrapped.core.worker import process_job
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'text': 'hi'}]}))
    fingerprint, payload = build_job_payload(tmp_path, 'chat.json', '1', AnalysisConfig(owner_id='u'))
    payload['lexical_snapshot']['options']['top_n'] = 999
    class Repo:
        def __init__(self): self.states = []
        def update_job(self, job_id, worker_id, phase, progress, **kwargs): self.states.append((phase, kwargs.get('error_code')))
        def save_import(self, **kwargs): raise AssertionError('tampered job must not import')
    repo = Repo()
    assert not process_job(repo, {'id':'job', 'lease_token':'token', 'payload':payload, 'fingerprint':fingerprint}, 'worker', tmp_path)
    assert repo.states[-1] == ('failed', 'invalid_job')


def test_pair_selection_order_is_canonical(tmp_path):
    raw = {'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'text': 'hi'}]}
    enriched = {'id': 1, 'messages': [{**raw['messages'][0], 'local_asr': {'status': 'completed', 'text': 'x'}}]}
    (tmp_path / 'raw.json').write_text(json.dumps(raw))
    (tmp_path / 'enriched.json').write_text(json.dumps(enriched))
    config = AnalysisConfig(owner_id='u')
    left, _ = build_job_payload(tmp_path, 'raw.json', '1', config, enriched='enriched.json')
    right, payload = build_job_payload(tmp_path, 'enriched.json', '1', config, enriched='raw.json')
    assert left == right
    assert [s['role'] for s in payload['sources']] == ['raw', 'enriched']


def test_saved_import_is_reused_without_parsing(tmp_path, monkeypatch):
    import sys, types
    from telegram_wrapped.core import worker
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'date_unixtime': '1771400000', 'text': 'hi'}]}))
    key, payload = build_job_payload(tmp_path, 'chat.json', '1', AnalysisConfig(owner_id='u'))
    job = {'id': 'job', 'lease_token': 'token', 'payload': payload, 'fingerprint': key}
    monkeypatch.setitem(sys.modules, 'telegram_wrapped.core.comparison', types.SimpleNamespace(comparison_features=lambda *args: {}))
    class Repo:
        source = None
        def update_job(self, *args, **kwargs): pass
        def find_import(self, account, chat, fingerprint): return 1 if self.source and self.fingerprint == fingerprint else None
        def save_import(self, **kwargs):
            self.fingerprint = kwargs['fingerprint']; self.source = kwargs['source']; self.messages = kwargs['messages']; return 1
        def get_import(self, source_id): return self.source
        def load_messages(self, source_id): return self.messages
        def complete(self, *args, **kwargs): self.run = args[3]
    repo = Repo()
    assert worker.process_job(repo, job, 'worker', tmp_path)
    monkeypatch.setattr(worker, 'load_messages', lambda *a, **k: pytest.fail('parser called'))
    monkeypatch.setattr(worker, 'inspect_source', lambda *a, **k: pytest.fail('parser called'))
    assert worker.process_job(repo, job, 'worker', tmp_path)
    assert repo.run['effective_coverage']['period_coverage_complete'] is False
