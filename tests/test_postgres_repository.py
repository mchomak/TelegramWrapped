import os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import pytest

from telegram_wrapped.analytics.models import Message, MessageKey, Reaction
if not os.environ.get('TW_TEST_DATABASE_URL'):
    pytest.importorskip('psycopg')
from telegram_wrapped.core.postgres import Repository

DSN = os.environ.get('TW_TEST_DATABASE_URL')
pytestmark = pytest.mark.skipif(not DSN, reason='requires isolated synthetic PostgreSQL')

@pytest.fixture
def repo():
    import uuid
    import psycopg
    from psycopg.conninfo import make_conninfo
    schema = 'test_' + uuid.uuid4().hex
    with psycopg.connect(DSN, autocommit=True) as db:
        db.execute(psycopg.sql.SQL('CREATE SCHEMA {}').format(psycopg.sql.Identifier(schema)))
    repository = Repository(make_conninfo(DSN, options='-c search_path=' + schema))
    repository.migrate()
    return repository

def test_import_versions_keep_reactions_and_typed_messages(repo):
    key = MessageKey('synthetic-account', 'synthetic-chat', 1)
    message = Message(key, actor_id='a', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', written_text='synthetic', reactions=(Reaction(key, 'x', 2),))
    first = repo.save_import(account_namespace='synthetic-account', chat_id='synthetic-chat', fingerprint='import-1', source={'title': 'synthetic'}, messages=[message])
    assert repo.save_import(account_namespace='synthetic-account', chat_id='synthetic-chat', fingerprint='import-1', source={'title': 'synthetic'}, messages=[message]) == first
    second = repo.save_import(account_namespace='synthetic-account', chat_id='synthetic-chat', fingerprint='import-2', source={'title': 'synthetic'}, messages=[Message(key, reactions=(Reaction(key, 'x', 4),))])
    assert first != second
    assert repo.get_import(first)['title'] == 'synthetic'
    assert repo.load_messages(first) == [message]
    assert repo.load_messages(second)[0].reactions[0].snapshot_count == 4

def test_concurrent_enqueue_and_lease_ownership(repo):
    import uuid
    fingerprint = uuid.uuid4().hex
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(lambda _: repo.enqueue(fingerprint, {'chat_id': 'synthetic'}), range(4)))
    assert len({job['id'] for job in jobs}) == 1
    claimed = repo.claim('worker-a')
    assert claimed['id'] == jobs[0]['id']
    assert repo.claim('worker-b') is None
    with pytest.raises(ValueError):
        repo.update_job(claimed['id'], 'worker-b', 'running', 0.5, lease_token=claimed['lease_token'])
    repo.update_job(claimed['id'], 'worker-a', 'running', 0.5, lease_token=claimed['lease_token'])
    assert repo.get_job(claimed['id'])['progress'] == 0.5
    repo.cancel_job(claimed['id'])

def test_completion_cache_and_history_are_immutable(repo):
    import uuid
    fingerprint = uuid.uuid4().hex
    source = repo.save_import(account_namespace='synthetic-account', chat_id='test-complete', fingerprint=fingerprint, source={'title':'example'}, messages=[])
    job = repo.enqueue(fingerprint, {'chat_id':'test-complete'})
    claimed = repo.claim('worker-complete')
    assert claimed['id'] == job['id']
    run = {'run_id':uuid.uuid4().hex, 'chat_id':'test-complete', 'title':'example', 'period_start':'2026-01-01T00:00:00+00:00', 'period_end':'2027-01-01T00:00:00+00:00', 'metrics':{'a1': {'status':'computed','value':2}}, 'analysis_config':{'mode':'written'}, 'lexical_snapshot':None}
    repo.complete(job['id'], 'worker-complete', source, run, {'counts': [1, 2]}, lease_token=claimed['lease_token'])
    assert repo.get_run(run['run_id']) == {**run, 'source_version_id': source, 'run_status': 'completed'}
    assert repo.get_features(run['run_id']) == {'counts':[1, 2]}
    assert repo.run_titles([run['run_id'], 'missing']) == {run['run_id']: 'example'}
    assert repo.enqueue(fingerprint, {})['run_id'] == run['run_id']
    rerun = repo.enqueue(fingerprint, {}, force=True)
    assert rerun['phase'] == 'queued'
    repo.cancel_job(rerun['id'])
    assert any(row['id'] == run['run_id'] for row in repo.list_runs(query='example'))
    with pytest.raises(ValueError, match='lease_lost'):
        repo.complete(job['id'], 'worker-complete', source, run, {}, lease_token=claimed['lease_token'])


def test_cancelled_worker_cannot_complete_and_comparison_is_frozen(repo):
    import uuid
    fingerprint = uuid.uuid4().hex
    source = repo.save_import(account_namespace='synthetic-account', chat_id='cancel', fingerprint=fingerprint, source={}, messages=[])
    job = repo.enqueue(fingerprint, {})
    # A forced rerun from the preceding test is still queued: cancel it first.
    while True:
        claimed = repo.claim('worker-cancel')
        assert claimed is not None
        if claimed['id'] == job['id']:
            break
        repo.cancel_job(claimed['id'])
    repo.cancel_job(job['id'])
    with pytest.raises(ValueError, match='lease_lost'):
        repo.complete(job['id'], 'worker-cancel', source, {'run_id': uuid.uuid4().hex, 'metrics': {'a1': {'status': 'computed'}}}, {}, lease_token=claimed['lease_token'])
    snapshot = {'results': [{'metric':'j1','value':3}]}
    comparison_id = repo.save_comparison(snapshot)
    snapshot['results'][0]['value'] = 4
    assert repo.get_comparison(comparison_id)['results'][0]['value'] == 3

def test_error_result_is_not_cached_and_recovery_rejects_stale_lease(repo):
    import uuid
    import psycopg
    fingerprint = uuid.uuid4().hex
    source = repo.save_import(account_namespace='synthetic-account', chat_id='errors', fingerprint=fingerprint, source={}, messages=[])
    job = repo.enqueue(fingerprint, {})
    claimed = repo.claim('worker-old', lease_seconds=60)
    assert claimed['id'] == job['id']
    with psycopg.connect(repo.dsn) as db:
        db.execute("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (job['id'],))
    assert repo.recover_jobs() >= 1
    newer = repo.claim('worker-new')
    assert newer['id'] == job['id'] and newer['lease_token'] != claimed['lease_token']
    with pytest.raises(ValueError, match='lease_lost'):
        repo.update_job(job['id'], 'worker-old', 'running', .5, lease_token=claimed['lease_token'])
    run = {'run_id':uuid.uuid4().hex, 'metrics': {'a1': {'status':'error'}}}
    repo.complete(job['id'], 'worker-new', source, run, {}, lease_token=newer['lease_token'])
    assert repo.get_job(job['id'])['phase'] == 'failed'
    fresh = repo.enqueue(fingerprint, {})
    assert fresh['phase'] == 'queued' and fresh['id'] != job['id']
    repo.cancel_job(fresh['id'])

def test_versioned_migrations_and_indexed_evidence(repo):
    key = MessageKey('synthetic-account', 'evidence', 17)
    msg = Message(key, written_text='synthetic')
    source = repo.save_import(account_namespace='synthetic-account', chat_id='evidence', fingerprint='v1', source={}, messages=[msg])
    from psycopg.types.json import Jsonb
    with repo._connect() as db:
        db.execute('INSERT INTO semantic_readiness(id,snapshot) VALUES(true,%s)', (Jsonb({'marker':'synthetic'}),))
    repo.migrate()
    assert repo.find_import('synthetic-account', 'evidence', 'v1') == source
    assert repo.get_message(source, 17) == msg
    assert repo.get_message(source, 18) is None
    with repo._connect() as db:
        assert [r['version'] for r in db.execute('SELECT version FROM schema_migrations ORDER BY version').fetchall()] == ['001', '002', '003', '004', '005']
        assert db.execute('SELECT snapshot FROM semantic_readiness WHERE id=true').fetchone()['snapshot'] == {'marker':'synthetic'}
        tables = db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema() AND table_name LIKE 'semantic_%'").fetchall()
        assert {r['table_name'] for r in tables} == {'semantic_readiness', 'semantic_revisions', 'semantic_units', 'semantic_attachments'}

def test_history_summary_from_source_version(repo):
    import uuid
    fingerprint = uuid.uuid4().hex
    source = repo.save_import(account_namespace='synthetic-account', chat_id='history', fingerprint=fingerprint, source={'type':'personal','participants':[{'id':'a'}], 'coverage': {'status':'unknown'}}, messages=[])
    job = repo.enqueue(fingerprint, {'chat_id':'history'})
    claimed = repo.claim('history-worker')
    run_id = uuid.uuid4().hex
    repo.complete(job['id'], 'history-worker', source, {'run_id':run_id, 'chat_id':'history', 'metrics':{'a1':{'status':'computed'}}, 'status_counts':{'computed':1}, 'asr_coverage':{'available':0}}, {}, lease_token=claimed['lease_token'])
    row = repo.list_runs(query='history')[0]
    assert row['id'] == run_id
    assert row['chat_type'] == 'personal'
    assert row['participants'] == [{'id':'a'}]
    assert row['status_counts'] == {'computed':1}
    assert row['message_count'] == 0
    assert row['source_fingerprint'] == fingerprint
    assert row['latest'] is True and row['stale'] is False

def test_run_metrics_separate_from_payload_and_exclude_slices(repo):
    import uuid
    key = uuid.uuid4().hex
    source = repo.save_import(account_namespace='synthetic', chat_id='large', fingerprint=key, source={}, messages=[])
    job = repo.enqueue(key, {'chat_id':'large'})
    claim = repo.claim('large-worker')
    run = {'run_id':uuid.uuid4().hex, 'chat_id':'large', 'metrics':{'a1':{'status':'computed','value':'x' * 100000, 'scope': {'author':'a'}}}}
    repo.complete(job['id'], 'large-worker', source, run, {}, lease_token=claim['lease_token'])
    with repo._connect() as db:
        assert 'metrics' not in db.execute('SELECT payload FROM runs WHERE id=%s', (run['run_id'],)).fetchone()['payload']
    repo.save_slice(run['run_id'], 'a', None, {'a1':{'status':'computed','value':'slice'}})
    assert repo.get_run(run['run_id']) == {**run, 'source_version_id':source, 'run_status':'completed'}
