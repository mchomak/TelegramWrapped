import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from telegram_wrapped.analytics.models import Message, MessageKey
from telegram_wrapped.core.annual_import import (
    ImportError,
    REVIEWED,
    REVIEW_NOTES,
    SCHEMA,
    calendar_metrics,
    load_bundle,
    prepare_calendar,
)
from telegram_wrapped.core.semantic_ui import overlay

DIGEST = 'a' * 64
START = '2026-01-01T00:00:00+03:00'
END = '2027-01-01T00:00:00+03:00'
SENT = '2026-02-15T12:00:11+03:00'
SOURCE = {'sha256': DIGEST, 'role': 'enriched'}


def write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding='utf-8')


@pytest.fixture
def fixture(tmp_path):
    plan = {'schema': SCHEMA, 'timezone': 'Europe/Moscow', 'model': 'synthetic',
            'source_sha256': DIGEST, 'message_count': 1, 'start': START, 'end_exclusive': END}
    write(tmp_path, 'PLAN.json', plan)
    write(tmp_path, 'source_map.json', {'1': {'message_id': 42, 'chat_id': 'chat', 'sent_at': SENT}})
    raw_result = {'raw_content': 'synthetic response'}
    write(tmp_path, 'runs/attempt.json', raw_result)
    item = {'title': 'Synthetic candidate', 'description': 'Synthetic description', 'labels': ['quote', 'theme'],
            'anchor': 1, 'evidence': [1], 'quote': {'id': 1, 'field': 'w', 'text': 'fixture excerpt'}}
    candidate = {'candidate_id': 'fixture', 'item': item, 'owned': True, 'errors': [], 'from': 'attempt'}
    months = {f'2026-{month:02}': {'all_candidates': [], 'ready_for_review': [], 'attempts': []} for month in range(1, 13)}
    months['2026-02'].update(all_candidates=[candidate], ready_for_review=['fixture'],
                             attempts=[{'file': 'runs/attempt.json'}])
    write(tmp_path, 'RESULTS.json', {'schema': SCHEMA, 'months': months, 'manifest': 'PLAN.json',
                                    'source_map': 'source_map.json'})
    run = {'run_id': 'a' * 32, 'chat_id': 'chat', 'account_namespace': 'acct', 'mode': 'combined',
           'timezone': 'Europe/Moscow', 'source': {'sha256': DIGEST},
           'source_manifest': {'sources': [SOURCE]}, 'period_start': START, 'period_end': END}
    scope = {'status': 'completed', 'payload': run, 'source': {'manifest': run['source_manifest']},
             'chat_id': 'chat', 'source_chat_id': 'chat', 'account_namespace': 'acct', 'source_id': 1,
             'period_start': datetime.fromisoformat(START), 'period_end': datetime.fromisoformat(END)}
    message = Message(MessageKey('acct', 'chat', 42), timestamp=datetime.fromisoformat(SENT),
                      timestamp_precision='second', written_text='A fixture excerpt.', source_refs=(DIGEST,))
    return tmp_path, scope, message, candidate


def test_verified_revision_candidates_and_raw_archive(fixture):
    root, scope, message, candidate = fixture
    revised = {**candidate['item'], 'title': 'Revised synthetic candidate'}
    write(root, 'REVIEWED.json', {'schema': REVIEWED, 'base': 'RESULTS.json', 'notes': [
        {'candidate_id': 'fixture', 'decision': 'edit', 'reason': 'Synthetic review', 'revised_item': revised}],
        'months': {'2026-02': [{**candidate, 'item': revised}]}})
    bundle = load_bundle(root)
    calendar = prepare_calendar(bundle, scope, [message], 'revision')
    original = calendar['months']['2026-02']['all_candidates'][0]
    review = calendar['months']['2026-02']['reviewed'][0]
    assert original['title'] != review['title']
    assert original['decision'] == review['decision'] == 'edit'
    assert review['evidence'] == [{'account_id': 'acct', 'chat_id': 'chat', 'message_id': 42}]
    assert review['quote']['message_key'] == review['evidence'][0]
    assert review['quote']['verified'] is True
    assert calendar['edits'][0]['revised_candidate'] == review
    assert len(calendar['months']) == 12
    assert 'runs/attempt.json' in calendar['artifacts']
    assert json.loads(bundle.artifacts['runs/attempt.json'])['raw_content'] == 'synthetic response'
    metrics = calendar_metrics(calendar, {})
    assert metrics['i7']['status'] == 'partial'
    assert metrics['i2']['details']['winners']['2026-02'] is None
    assert 'i1' in calendar['unprocessed_metrics'] and 'i1' not in metrics


def test_review_requests_and_manually_added_item_remain_distinct(fixture):
    root, scope, message, _ = fixture
    write(root, 'REVIEW_NOTES.json', {'schema': REVIEW_NOTES, 'base': 'RESULTS.json', 'notes': [
        {'candidate_id': 'fixture', 'decision': 'split', 'reason': 'Split later', 'extra_evidence': [1]}],
        'supplements': [{'id': 'manual', 'month': '2026-02', 'also_visible_in': ['2026-03'],
                         'origin': 'synthetic_manual', 'labels': ['conversation'],
                         'title': 'Manual title', 'description': 'Manual description', 'anchor': 1,
                         'evidence': [1], 'confirmed_by': 'synthetic check'}]})
    calendar = prepare_calendar(load_bundle(root), scope, [message], 'revision')
    request, manual = calendar['months']['2026-02']['reviewed']
    assert request['review_state'] == 'change_requested'
    assert manual['review_state'] == 'selected'
    assert manual['also_visible_in'] == ['2026-03']
    assert calendar['edits'][0]['extra_evidence'] == manual['evidence']
    assert 'i7' not in calendar_metrics(calendar, {})


def test_scope_mismatch_never_links_messages(fixture):
    root, scope, message, _ = fixture
    bundle = load_bundle(root)
    wrong_digest = {**scope, 'payload': {**scope['payload'], 'source': {'sha256': 'b' * 64}}}
    with pytest.raises(ImportError, match='source_digest_mismatch'):
        prepare_calendar(bundle, wrong_digest, [message], 'revision')
    moved = replace(message, timestamp=datetime.fromisoformat(SENT.replace('12:00', '12:01')))
    with pytest.raises(ImportError, match='source_map_timestamp_mismatch'):
        prepare_calendar(bundle, scope, [moved], 'revision')
    foreign = replace(message, key=MessageKey('acct', 'another-chat', 42))
    with pytest.raises(ImportError, match='message_scope_mismatch'):
        prepare_calendar(bundle, scope, [foreign], 'revision')


def test_quote_text_is_checked_in_the_enriched_source(fixture):
    root, scope, message, _ = fixture
    calendar = prepare_calendar(load_bundle(root), scope, [replace(message, written_text='Other text')], 'revision')
    original = calendar['months']['2026-02']['all_candidates'][0]
    assert original['quote']['verified'] is False
    assert 'quote_unverified_in_source' in original['errors']


def test_annual_overlay_keeps_supported_ids_from_other_revisions():
    calendar = {'id': 'annual', 'snapshot': {'kind': 'annual_calendar', 'stages': ['themes']},
                'metrics': {'i2': {'status': 'partial', 'value': 2}}}
    local = {'id': 'local', 'snapshot': {'stages': ['themes']},
             'metrics': {'i1': {'status': 'partial', 'value': 4}, 'i2': {'status': 'partial', 'value': 8}}}
    result = overlay({'metrics': {}}, [calendar, local])
    assert result['metrics']['i1']['semantic_provenance']['revision_id'] == 'local'
    assert result['metrics']['i2']['value'] == 2


def test_postgres_import_has_atomic_idempotency_and_raw_archive(fixture):
    import os
    import uuid
    from concurrent.futures import ThreadPoolExecutor

    dsn = os.environ.get('TW_TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('requires isolated synthetic PostgreSQL')
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from telegram_wrapped.core.postgres import Repository

    root, scope, message, _ = fixture
    schema = 'annual_test_' + uuid.uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    repository = Repository(make_conninfo(dsn, options='-c search_path=' + schema))
    repository.migrate()
    run = {**scope['payload'], 'metrics': {'a1': {'status': 'computed', 'value': 1}}}
    source_id = repository.save_import(account_namespace='acct', chat_id='chat', fingerprint='synthetic-source',
                                       source=scope['source'], messages=[message])
    job = repository.enqueue('synthetic-run', {})
    claimed = repository.claim('worker')
    repository.complete(job['id'], 'worker', source_id, run, {}, lease_token=claimed['lease_token'])
    bundle = load_bundle(root)
    assert repository.get_calendar(run['run_id']) is None
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: repository.import_calendar(run['run_id'], bundle), range(2)))
    assert sorted(result['imported'] for result in results) == [False, True]
    assert len({result['revision_id'] for result in results}) == 1
    calendar = repository.get_calendar(run['run_id'], include_raw=True)
    assert calendar['raw_attempts'] == {'runs/attempt.json': {'raw_content': 'synthetic response'}}
    assert 'raw_attempts' not in repository.get_calendar(run['run_id'])
    with repository._connect() as db:
        assert db.execute('SELECT count(*) AS n FROM semantic_revisions').fetchone()['n'] == 1
        assert db.execute('SELECT count(*) AS n FROM annual_calendar_artifacts').fetchone()['n'] == 4
    assert repository.get_run(run['run_id'])['metrics'] == run['metrics']
