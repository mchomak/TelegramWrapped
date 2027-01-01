import json
from telegram_wrapped.core.sources import inspect_source, load_messages
from telegram_wrapped.core.runner import run_analysis


def test_enriched_source_and_registry(tmp_path):
    source = tmp_path / 'sample.json'
    source.write_text(json.dumps({'id': 42, 'name': 'Test', 'type': 'personal_chat', 'messages': [{'id': 1, 'type': 'message', 'from_id': 'user1', 'date_unixtime': '1767225600', 'text': ['hello ', {'type': 'bold', 'text': 'world'}], 'local_asr': {'status': 'completed', 'text': 'speech'}}, {'id': 2, 'type': 'message', 'from_id': 'user2', 'date_unixtime': '1767225601', 'text': 'other', 'local_asr': {'status': 'failed', 'text': 'bad'}}]}), encoding='utf-8')
    info = inspect_source(source)
    assert info['chats'][0]['asr_count'] == 1
    messages = load_messages(source, '42')
    assert messages[0].written_text == 'hello world'
    assert messages[0].spoken_text == 'speech'
    assert messages[1].spoken_text == ''
    results = run_analysis(messages)
    assert len(results) == 134
    assert sum(r.status == 'deferred' for r in results.values()) == 24


def test_missing_id_requires_mapping_and_import_is_idempotent(tmp_path):
    import sqlite3
    import pytest
    from telegram_wrapped.core.storage import import_source
    source = tmp_path / 'one.json'
    source.write_text(json.dumps({'messages': [{'id': 1, 'type': 'message', 'text': 'x'}]}), encoding='utf-8')
    with pytest.raises(ValueError, match='mapping'):
        inspect_source(source)
    db = tmp_path / 'store.sqlite'
    assert import_source(source, db, 'mapped', chat_id_override='mapped') is True
    assert import_source(source, db, 'mapped', chat_id_override='mapped') is False
    with sqlite3.connect(db) as conn:
        assert conn.execute('select count(*) from messages').fetchone()[0] == 1


def test_v1_migration_backfills_without_inventing_coverage_and_rolls_back(tmp_path):
    import sqlite3
    import pytest
    from telegram_wrapped.core.storage import _SCHEMA, import_source
    source, db = tmp_path / 'new.json', tmp_path / 'store.sqlite'
    source.write_text(json.dumps({'id': 42, 'messages': [{'id': 3, 'from_id': 'b', 'text': 'new'}]}), encoding='utf-8')
    with sqlite3.connect(db) as conn:
        conn.executescript(_SCHEMA)
        conn.execute("INSERT INTO sources VALUES (1,'old','','1')")
        conn.execute('INSERT INTO messages VALUES (?,?,?,?,?)', (1, '1', 'a', None, json.dumps({'id': 1, 'from_id': 'a', 'from': 'Alice'})))
        conn.execute('INSERT INTO messages VALUES (?,?,?,?,?)', (1, '2', None, None, json.dumps({'id': 2, 'type': 'service'})))
    assert import_source(source, db, '42') is True
    with sqlite3.connect(db) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 2
        assert conn.execute('SELECT actor_id, display_name FROM participants WHERE source_id=1').fetchall() == [('a', 'Alice')]
        assert conn.execute('SELECT message_id FROM service_events WHERE source_id=1').fetchall() == [('2',)]
        assert conn.execute('SELECT start, end, complete FROM coverage WHERE source_id=1').fetchone() == (None, None, 0)
    assert import_source(source, db, '42') is False
    broken = tmp_path / 'broken.sqlite'
    with sqlite3.connect(broken) as conn:
        conn.executescript(_SCHEMA)
        conn.execute("INSERT INTO sources VALUES (1,'old','','1')")
        conn.execute("INSERT INTO messages VALUES (1,'1',NULL,NULL,'invalid')")
    with pytest.raises(ValueError):
        import_source(source, broken, '42')
    with sqlite3.connect(broken) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] == 1
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='coverage'").fetchone() is None
        assert conn.execute('SELECT raw_json FROM messages').fetchone() == ('invalid',)


def test_import_explicit_coverage_only_with_confirmed_boundaries(tmp_path):
    import sqlite3
    import pytest
    from datetime import datetime, timezone
    from telegram_wrapped.analytics.models import CoverageWindow
    from telegram_wrapped.core.storage import import_source
    source, db = tmp_path / 'new.json', tmp_path / 'store.sqlite'
    source.write_text(json.dumps({'id': 42, 'messages': []}), encoding='utf-8')
    with pytest.raises(ValueError, match='boundaries'):
        import_source(source, db, '42', coverage=CoverageWindow(complete=True))
    window = CoverageWindow(start=datetime(2026,1,1,tzinfo=timezone.utc), end=datetime(2026,2,1,tzinfo=timezone.utc), source='user', complete=True)
    assert import_source(source, db, '42', coverage=window)
    assert import_source(source, db, '42', coverage=window) is False
    second = CoverageWindow(start=window.start, end=datetime(2026,3,1,tzinfo=timezone.utc), source='user', complete=False)
    assert import_source(source, db, '42', coverage=second) is False
    assert import_source(source, db, '42') is False
    with sqlite3.connect(db) as conn:
        assert conn.execute('SELECT start,end,source,complete FROM coverage').fetchone() == (window.start.isoformat(), window.end.isoformat(), 'user', 1)
        assert conn.execute('SELECT count(*) FROM coverage_declarations').fetchone()[0] == 2
        assert conn.execute('SELECT end,complete FROM coverage_declarations ORDER BY end').fetchall() == [(window.end.isoformat(), 1), (second.end.isoformat(), 0)]


def test_unknown_or_malformed_database_is_not_modified(tmp_path):
    import sqlite3
    import pytest
    from telegram_wrapped.core.storage import import_source
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 42, 'messages': []}), encoding='utf-8')
    for version in (0, 2):
        db = tmp_path / f'unknown{version}.sqlite'
        with sqlite3.connect(db) as conn:
            conn.execute('CREATE TABLE unrelated (value TEXT)')
            conn.execute("INSERT INTO unrelated VALUES ('preserve')")
            conn.execute(f'PRAGMA user_version={version}')
        with pytest.raises(ValueError, match='schema'):
            import_source(source, db, '42')
        with sqlite3.connect(db) as conn:
            assert conn.execute('PRAGMA user_version').fetchone()[0] == version
            assert conn.execute('SELECT value FROM unrelated').fetchone() == ('preserve',)
            assert conn.execute("SELECT name FROM sqlite_master WHERE name='sources'").fetchone() is None


def test_full_account_same_message_id_is_distinct(tmp_path):
    source = tmp_path / 'account.json'
    source.write_text(json.dumps({'chats': {'list': [{'id': 1, 'messages': [{'id': 9, 'text': 'one'}]}, {'id': 2, 'messages': [{'id': 9, 'text': 'two'}]}]}}), encoding='utf-8')
    assert load_messages(source, '1')[0].key != load_messages(source, '2')[0].key
    assert len(inspect_source(source)['chats']) == 2


def test_conflicting_message_ids_and_invalid_asr_rejected(tmp_path):
    import pytest
    source = tmp_path / 'bad.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 3, 'text': 'a'}, {'id': 3, 'text': 'b'}]}), encoding='utf-8')
    with pytest.raises(ValueError, match='Conflicting'):
        load_messages(source, '1')


def test_missing_null_and_empty_asr_are_retained_as_incomplete(tmp_path):
    import pytest
    from telegram_wrapped.core.coverage import asr_coverage
    source = tmp_path / 'synthetic.json'
    rows = [{'id': i, 'media_type': 'voice_message', 'local_asr': value} for i, value in enumerate([None, {'status':'completed'}, {'status':'completed','text':None}, {'status':'completed','text':''}, {'status':'failed','text':'not usable'}], 1)]
    source.write_text(json.dumps({'id':1,'messages':rows}), encoding='utf-8')
    messages = load_messages(source, '1')
    assert [m.spoken_text for m in messages] == ['', '', '', '', '']
    assert [m.asr_status for m in messages] == [None, 'completed', 'completed', 'completed', 'failed']
    assert messages[0].metadata['asr_diagnostic'] == 'null_record'
    assert messages[1].metadata['asr_diagnostic'] == 'missing_completed_text'
    assert messages[2].metadata['asr_diagnostic'] == 'missing_completed_text'
    assert asr_coverage(messages)['total']['invalid_completed'] == 3
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 3, 'local_asr': {'status': 'completed', 'text': ['not text']}}]}), encoding='utf-8')
    with pytest.raises(ValueError, match='ASR'):
        load_messages(source, '1')


def test_whitespace_only_completed_asr_is_not_counted_as_valid(tmp_path):
    from telegram_wrapped.core.coverage import asr_coverage
    source = tmp_path / 'whitespace-asr.json'
    source.write_text(json.dumps({'id': 1, 'type': 'personal_chat', 'messages': [
        {'id': 1, 'type': 'message', 'from_id': 'a', 'media_type': 'voice_message',
         'local_asr': {'status': 'completed', 'text': '   \t  '}}
    ]}), encoding='utf-8')

    messages = load_messages(source, '1')
    results = run_analysis(messages)

    assert messages[0].spoken_text == ''
    assert messages[0].metadata['asr_diagnostic'] == 'empty_completed_text'
    assert asr_coverage(messages)['total']['invalid_completed'] == 1
    assert results['c6'].value['completed_nonempty_asr_files'] == 0


def test_pair_requires_equal_history_and_original_fields(tmp_path):
    import pytest
    from telegram_wrapped.core.sources import load_pair
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    base = {'id': 123, 'messages': [{'id': 1, 'type': 'message', 'from_id': 'user1', 'date_unixtime': '1767225600', 'text': 'x', 'media_type': 'voice_message', 'file': 'voice.ogg'}]}
    raw.write_text(json.dumps(base), encoding='utf-8')
    enriched.write_text(json.dumps({'id': 123, 'messages': [{**base['messages'][0], 'local_asr': {'status': 'completed', 'text': 'voice'}}]}), encoding='utf-8')
    paired = load_pair(raw, enriched, '123')
    assert paired[0].spoken_text == 'voice'
    assert len(paired[0].source_refs) == 2
    enriched.write_text(json.dumps({'id': 123, 'messages': [{'id': 1, 'text': 'different', 'local_asr': {'status': 'completed', 'text': 'voice'}}]}), encoding='utf-8')
    with pytest.raises(ValueError, match='conflict'):
        load_pair(raw, enriched, '123')
    enriched.write_text(json.dumps({'id': 123, 'messages': []}), encoding='utf-8')
    with pytest.raises(ValueError, match='history'):
        load_pair(raw, enriched, '123')


def test_pair_rejects_absent_original_fields(tmp_path):
    import pytest
    from telegram_wrapped.core.sources import load_pair
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    original = {'id': 1, 'type': 'message', 'from_id': 'synthetic', 'date_unixtime': '1767225600', 'text': 'hello', 'file': 'voice.ogg', 'media_type': 'voice_message'}
    raw_payload = {'id': 123, 'messages': [original]}
    enriched_payload = {'id': 123, 'messages': [{**original, 'local_asr': {'status': 'completed', 'text': 'speech'}}]}
    raw_payload['messages'][0]['duration_seconds'] = 12
    raw.write_text(json.dumps(raw_payload), encoding='utf-8')
    enriched.write_text(json.dumps(enriched_payload), encoding='utf-8')
    before = (raw.read_bytes(), enriched.read_bytes())
    with pytest.raises(ValueError, match='conflict'):
        load_pair(raw, enriched, '123')
    assert before == (raw.read_bytes(), enriched.read_bytes())
    for explicit in (None, '', 'different'):
        enriched_payload['messages'][0]['text'] = explicit
        enriched.write_text(json.dumps(enriched_payload), encoding='utf-8')
        with pytest.raises(ValueError, match='conflict'):
            load_pair(raw, enriched, '123')


def test_pair_rejects_id_only_and_missing_critical_identity(tmp_path):
    import pytest
    from telegram_wrapped.core.sources import load_pair
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    original = {'id': 1, 'type': 'message', 'from_id': 'a', 'date_unixtime': '1767225600', 'text': 'secret', 'file': 'a.ogg', 'media_type': 'voice_message'}
    raw.write_text(json.dumps({'id': 123, 'messages': [original]}), encoding='utf-8')
    for field in ('type', 'from_id', 'date_unixtime', 'text', 'file', 'media_type'):
        candidate = {key: value for key, value in original.items() if key != field}
        candidate['local_asr'] = {'status': 'completed', 'text': 'speech'}
        enriched.write_text(json.dumps({'id': 123, 'messages': [candidate]}), encoding='utf-8')
        with pytest.raises(ValueError, match='conflict'):
            load_pair(raw, enriched, '123')
    enriched.write_text(json.dumps({'id': 123, 'messages': [{'id': 1, 'local_asr': {'status': 'completed', 'text': 'speech'}}]}), encoding='utf-8')
    with pytest.raises(ValueError, match='conflict'):
        load_pair(raw, enriched, '123')


def test_pair_conflicts_on_overlapping_identity_timestamp_and_media(tmp_path):
    import pytest
    from telegram_wrapped.core.sources import load_pair
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    row = {'id': 1, 'type': 'message', 'from_id': 'a', 'date_unixtime': '1767225600', 'text': '', 'media_type': 'voice_message', 'file': 'a.ogg'}
    raw.write_text(json.dumps({'id': 123, 'messages': [row, row]}), encoding='utf-8')
    for field, replacement in [('from_id', 'b'), ('date_unixtime', '1767225601'), ('file', 'b.ogg')]:
        candidate = {**row, field: replacement, 'local_asr': {'status': 'completed', 'text': 'speech'}}
        enriched.write_text(json.dumps({'id': 123, 'messages': [candidate]}), encoding='utf-8')
        with pytest.raises(ValueError, match='conflict'):
            load_pair(raw, enriched, '123')
    enriched.write_text(json.dumps({'id': 123, 'messages': [{**row, 'local_asr': {'status': 'completed', 'text': 'speech'}}]}), encoding='utf-8')
    assert len(load_pair(raw, enriched, '123')) == 1


def test_pair_rejects_identical_incomplete_asr_but_accepts_matching_service(tmp_path):
    import pytest
    from telegram_wrapped.core.sources import load_pair
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    service = {'id': 2, 'type': 'service', 'action': 'pin_message', 'date': '2026-01-01T00:00:00'}
    def write(row):
        raw.write_text(json.dumps({'id': 123, 'messages': [row, service]}), encoding='utf-8')
        enriched.write_text(json.dumps({'id': 123, 'messages': [{**row, 'local_asr': {'status': 'completed', 'text': 'speech'}}, service]}), encoding='utf-8')
    write({'id': 1})
    with pytest.raises(ValueError, match='identity'):
        load_pair(raw, enriched, '123')
    valid = {'id': 1, 'type': 'message', 'from_id': 'a', 'date_unixtime': '1767225600', 'text': '', 'media_type': 'voice_message', 'file': 'a.ogg'}
    for field in ('type', 'from_id', 'date_unixtime', 'text', 'file'):
        write({key: value for key, value in valid.items() if key != field})
        with pytest.raises(ValueError, match='identity'):
            load_pair(raw, enriched, '123')
    for field in ('from_id', 'date_unixtime', 'text', 'file'):
        write({**valid, field: None})
        with pytest.raises(ValueError, match='identity'):
            load_pair(raw, enriched, '123')
    write(valid)
    assert len(load_pair(raw, enriched, '123')) == 2


def test_pair_asr_requires_supported_media_reference(tmp_path):
    import pytest
    from telegram_wrapped.core.sources import load_pair
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    common = {'id': 1, 'type': 'message', 'from_id': 'a', 'date_unixtime': '1767225600', 'text': ''}
    def pair(row, status='completed'):
        raw.write_text(json.dumps({'id': 123, 'messages': [row]}), encoding='utf-8')
        enriched.write_text(json.dumps({'id': 123, 'messages': [{**row, 'local_asr': {'status': status, 'text': 'speech'}}]}), encoding='utf-8')
        return load_pair(raw, enriched, '123')
    for row in (common, {**common, 'media_type':'voice_message'}, {**common, 'media_type':'sticker', 'file':'a.webp'}, {**common, 'file':'a.txt'}):
        with pytest.raises(ValueError, match='identity'):
            pair(row)
    for row in ({**common, 'media_type':'voice_message', 'file':'a.ogg'}, {**common, 'mime_type':'audio/mpeg', 'file':'a.mp3'}, {**common, 'media_type':'video_message', 'file':'a.mp4'}):
        assert pair(row)[0].spoken_text == 'speech'
    with pytest.raises(ValueError, match='identity'):
        pair(common, 'failed')


def test_telegram_media_kind_drives_analytics(tmp_path):
    source = tmp_path / 'media.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'type': 'message', 'media_type': 'voice_message', 'file': 'voice.ogg'}, {'id': 2, 'type': 'message', 'media_type': 'video_message', 'file': 'round.mp4'}, {'id': 3, 'type': 'message', 'text': 'hello'}]}), encoding='utf-8')
    messages = load_messages(source, '1')
    assert [m.message_type for m in messages] == ['voice_message', 'video_message', 'text']


def test_personal_chat_import_enables_implicit_reply(tmp_path):
    from dataclasses import replace
    from telegram_wrapped.analytics.models import AnalysisConfig
    from telegram_wrapped.analytics.responses import analyze_responses
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'type': 'personal_chat', 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'a'}, {'id': 2, 'from_id': 'b', 'date_unixtime': '1771400060', 'text': 'b'}]}), encoding='utf-8')
    imported = load_messages(source, '1')
    actual = analyze_responses(imported, AnalysisConfig())
    expected = analyze_responses([replace(m, chat_type='personal') for m in imported], AnalysisConfig())
    assert len(actual.selected_by_kind['implicit']) == 1
    assert actual.selected == expected.selected


def test_timestamp_disagreement_reported(tmp_path):
    source = tmp_path / 'dates.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'date_unixtime': '1767225600', 'date': '2026-01-02T03:00:00'}]}), encoding='utf-8')
    assert inspect_source(source)['chats'][0]['timestamp_conflicts'] == 1

def test_media_resolution_blocks_escape_and_hashes(tmp_path):
    import hashlib
    import pytest
    from telegram_wrapped.core.media import resolve_media, hash_media
    root = tmp_path / 'archive'
    root.mkdir()
    (root / 'voice.ogg').write_bytes(b'synthetic')
    assert resolve_media(root, 'voice.ogg') == root / 'voice.ogg'
    assert hash_media(root, 'voice.ogg') == hashlib.sha256(b'synthetic').hexdigest()
    for path in ('../outside', str(tmp_path / 'outside'), 'https://example.com/a', '(File not included)', 'missing'):
        with pytest.raises(ValueError):
            resolve_media(root, path)
    target = tmp_path / 'outside'
    target.write_bytes(b'outside')
    try:
        (root / 'link').symlink_to(target)
    except OSError:
        return
    with pytest.raises(ValueError):
        resolve_media(root, 'link')


def test_media_rankings_hash_identical_originals_and_exclude_posters(tmp_path):
    from telegram_wrapped.core.media import original_media_hashes, with_original_media_hashes

    (tmp_path / 'one.webp').write_bytes(b'same-sticker')
    (tmp_path / 'two.webp').write_bytes(b'same-sticker')
    (tmp_path / 'preview.jpg').write_bytes(b'preview')
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [
        {'id': 1, 'from_id': 'a', 'date': '2026-01-01T09:00:00', 'media_type': 'sticker',
         'file': 'one.webp', 'sticker_set_name': 'Named example'},
        {'id': 2, 'from_id': 'b', 'date': '2026-01-01T09:01:00', 'media_type': 'sticker', 'file': 'two.webp'},
        {'id': 3, 'from_id': 'b', 'date': '2026-01-01T09:02:00', 'media_type': 'animation',
         'file': 'missing.mp4', 'thumbnail': 'preview.jpg'},
    ]}), encoding='utf-8')
    messages = load_messages(source, '1')
    hashes = original_media_hashes(messages, {messages[0].source_refs[0]: tmp_path})
    assert hashes == {'1': hashes['2'], '2': hashes['1']}
    results = run_analysis(with_original_media_hashes(messages, hashes))
    assert results['e10'].value['top'] == [{'key': 'sha256:' + hashes['1'], 'count': 2}]
    assert results['e12'].value['top'][0]['name'] == 'Named example'
    assert results['e13'].value['top'] == []
    assert results['e13'].value['unknown_identity_sends'] == 1


def test_equal_timestamps_do_not_break_full_analysis(tmp_path):
    source = tmp_path / 'same-time.json'
    source.write_text(json.dumps({'id': 1, 'type': 'personal_chat', 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'a'}, {'id': 2, 'from_id': 'b', 'date_unixtime': '1771400000', 'text': 'b'}]}), encoding='utf-8')
    assert len(run_analysis(load_messages(source, '1'))) == 134


def test_import_closes_database_connection(tmp_path, monkeypatch):
    import sqlite3
    from telegram_wrapped.core import storage
    source = tmp_path / 'chat.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'text': 'x'}]}), encoding='utf-8')
    original = sqlite3.connect
    closed = []
    class TrackingConnection(sqlite3.Connection):
        def close(self):
            closed.append(True)
            super().close()
    monkeypatch.setattr(storage.sqlite3, 'connect', lambda path: original(path, factory=TrackingConnection))
    storage.import_source(source, tmp_path / 'db.sqlite', '1')
    assert closed == [True]
