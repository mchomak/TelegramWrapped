import json
from telegram_wrapped.core.source_candidates import find_candidates


def test_candidates_multiple_conflict_and_other_chat(tmp_path):
    def write(name, cid, text, asr=False):
        row = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00', 'from_id': 'user', 'text': text, 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
        if asr:
            row['local_asr'] = {'status': 'completed', 'text': 'sample'}
        (tmp_path / name).write_text(json.dumps({'id': cid, 'messages': [row]}), encoding='utf-8')
    write('raw.json', 1, 'one')
    write('a.json', 1, 'one', True)
    write('b.json', 1, 'one', True)
    write('conflict.json', 1, 'different', True)
    write('other.json', 2, 'one', True)
    result = find_candidates(tmp_path / 'raw.json', chat_id='1')
    assert result['requires_explicit_selection'] is True
    assert {c['filename'] for c in result['candidates'] if c['status'] == 'matching'} == {'a.json', 'b.json'}
    assert any(c['filename'] == 'conflict.json' and c['status'] == 'conflict' for c in result['candidates'])
    assert not any(c['filename'] == 'other.json' for c in result['candidates'])
    assert all('participants' not in c for c in result['candidates'])


def test_missing_chat_id_requires_mapping(tmp_path):
    import pytest
    source = tmp_path / 'raw.json'
    source.write_text(json.dumps({'messages': [{'id': 1, 'text': 'one'}]}), encoding='utf-8')
    with pytest.raises(ValueError):
        find_candidates(source, chat_id='explicit')
    result = find_candidates(source, chat_id='explicit', chat_id_override='explicit')
    assert result['requires_explicit_selection']
    assert result['candidates'] == []


def test_oversized_candidates_skipped_and_scan_bounded(tmp_path, monkeypatch):
    import telegram_wrapped.core.source_candidates as candidates
    source = tmp_path / 'raw.json'
    source.write_text(json.dumps({'id': 1, 'messages': []}), encoding='utf-8')
    (tmp_path / 'oversized.json').write_bytes(b' ' * 200)
    monkeypatch.setattr(candidates, 'MAX_JSON_BYTES', 100)
    result = candidates.find_candidates(source, chat_id='1')
    assert result['skipped_oversized'] == 1
    assert result['requires_explicit_selection']


def test_source_size_guard(tmp_path, monkeypatch):
    import pytest
    import telegram_wrapped.core.source_candidates as candidates
    source = tmp_path / 'raw.json'
    source.write_bytes(b' ' * 101)
    monkeypatch.setattr(candidates, 'MAX_JSON_BYTES', 100)
    with pytest.raises(ValueError):
        candidates.find_candidates(source, chat_id='1')
