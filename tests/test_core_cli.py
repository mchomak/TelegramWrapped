import json
from pathlib import Path
from telegram_wrapped.core.cli import main


def test_cli_exports_all_metrics(tmp_path):
    source = tmp_path / 'synthetic.json'
    source.write_text(json.dumps({'id': 42, 'type': 'personal_chat', 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}, {'id': 2, 'from_id': 'b', 'date_unixtime': '1771400060', 'text': 'hi'}]}), encoding='utf-8')
    assert main([str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path)]) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    from jsonschema import Draft202012Validator
    schema = json.loads((Path(__file__).resolve().parents[1] / 'docs/core/result.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator(schema).validate(data)
    assert len(data['metrics']) == 134
    assert data['source_manifest']['sources'][0]['role'] == 'unknown'
    assert data['source_manifest']['sources'][0]['account_namespace'] == 'local'
    assert len(data['run_id']) == 32
    assert data['account']['namespace'] == 'local' and data['account']['identity_verified'] is False
    assert data['coverage']['status'] == 'unknown'
    assert data['coverage']['start'] is None and data['coverage']['end'] is None
    assert sum(data['status_counts'].values()) == 134
    assert data['errors'] == []
    assert str(tmp_path) not in json.dumps(data['source_manifest'])
    assert len(list(tmp_path.glob('telegram-wrapped-*.html'))) == 1


def test_cli_manifest_role_is_per_chat_and_help_is_readable(tmp_path, capsys):
    import pytest
    source = tmp_path / 'account.json'
    row = {'id':1, 'type':'message', 'from_id':'a', 'date_unixtime':'1771400000', 'text':''}
    source.write_text(json.dumps({'chats':{'list':[{'id':1,'messages':[row]}, {'id':2,'messages':[{**row,'local_asr':{'status':'completed','text':'x'}}]}]}}), encoding='utf-8')
    assert main([str(source),'--chat-id','1','--owner-id','a','--output',str(tmp_path)]) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    assert data['source_manifest']['sources'][0]['role'] == 'unknown'
    assert all(d['kind'] != 'asr_preference' for d in data['source_manifest']['decisions'])
    with pytest.raises(SystemExit): main(['--help'])
    assert '???' not in capsys.readouterr().out


def test_cli_period_and_timezone_saved(tmp_path):
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}]}), encoding='utf-8')
    assert main([str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path), '--timezone', 'UTC', '--start', '2026-01-01T00:00:00+00:00', '--end', '2026-03-01T00:00:00+00:00']) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    assert data['period']['start'] == '2026-01-01T00:00:00+00:00'
    assert data['period']['end'] == '2026-03-01T00:00:00+00:00'
    assert data['timezone'] == 'UTC'


def test_cli_rejects_naive_period(tmp_path):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(['unused.json', '--chat-id', '1', '--owner-id', 'a', '--output', str(tmp_path), '--start', '2026-01-01T00:00:00'])
    assert exc.value.code == 2


def test_cli_explicit_chat_id_mapping(tmp_path):
    source = tmp_path / 'without-id.json'
    source.write_text(json.dumps({'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}]}), encoding='utf-8')
    assert main([str(source), '--chat-id', 'mapped', '--chat-id-override', 'mapped', '--owner-id', 'a', '--output', str(tmp_path)]) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    assert data['source_manifest']['sources'][0]['mapped_chat_id'] == 'mapped'


def test_cli_pair_manifest_and_conflict(tmp_path):
    import pytest
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    row = {'id': 1, 'type':'message', 'from_id':'a', 'date_unixtime':'1771400000', 'text':'', 'media_type':'voice_message', 'file':'voice.ogg'}
    raw.write_text(json.dumps({'id': 42, 'messages': [row]}), encoding='utf-8')
    enriched.write_text(json.dumps({'id': 42, 'messages': [{**row, 'local_asr': {'status':'completed', 'text':'speech'}}]}), encoding='utf-8')
    args = [str(raw), '--enriched', str(enriched), '--chat-id','42','--owner-id','a','--output',str(tmp_path)]
    assert main(args) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    assert [s['role'] for s in data['source_manifest']['sources']] == ['raw', 'enriched']
    assert {d['kind'] for d in data['source_manifest']['decisions']} == {'selected', 'asr_preference'}
    enriched.write_text(json.dumps({'id': 42, 'messages': [{**row, 'text':'conflict', 'local_asr': {'status':'completed', 'text':'speech'}}]}), encoding='utf-8')
    with pytest.raises(SystemExit): main(args)


def test_cli_explicit_pair_without_asr_keeps_user_selected_roles(tmp_path):
    raw, enriched = tmp_path / 'raw.json', tmp_path / 'enriched.json'
    row = {'id': 1, 'type': 'message', 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}
    raw.write_text(json.dumps({'id': 42, 'messages': [row]}), encoding='utf-8')
    enriched.write_text(json.dumps({'id': 42, 'name': 'synthetic', 'messages': [row]}), encoding='utf-8')
    assert main([str(raw), '--enriched', str(enriched), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path)]) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    assert [s['role'] for s in data['source_manifest']['sources']] == ['raw', 'enriched']

def test_cli_cache_hit_force_and_input_change(tmp_path, monkeypatch):
    import telegram_wrapped.core.cli as cli
    source = tmp_path / 'synthetic.json'
    def write(text):
        source.write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': text}]}), encoding='utf-8')
    write('hello')
    args = [str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path)]
    original = cli.run_analysis
    calls = []
    def counted(*a, **kw):
        calls.append(1)
        return original(*a, **kw)
    monkeypatch.setattr(cli, 'run_analysis', counted)
    assert cli.main(args) == 0
    assert cli.main(args) == 0
    assert len(calls) == 1
    assert cli.main(args + ['--force']) == 0
    assert len(calls) == 2
    write('changed')
    assert cli.main(args) == 0
    assert len(calls) == 3
    assert cli.main(args + ['--mode', 'written']) == 0
    assert len(calls) == 4

def test_cli_corrupt_cache_recomputes(tmp_path, monkeypatch):
    import telegram_wrapped.core.cli as cli
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}]}), encoding='utf-8')
    args = [str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path)]
    assert cli.main(args) == 0
    cache = next((tmp_path / '.telegram-wrapped-cache').glob('*.json'))
    cache.write_text('{broken', encoding='utf-8')
    original = cli.run_analysis
    calls = []
    def counted(*a, **kw):
        calls.append(1)
        return original(*a, **kw)
    monkeypatch.setattr(cli, 'run_analysis', counted)
    assert cli.main(args) == 0
    assert len(calls) == 1

def test_cli_rejects_pair_changed_after_loading(tmp_path, monkeypatch):
    import pytest
    import telegram_wrapped.core.cli as cli
    raw = tmp_path / 'raw.json'
    enriched = tmp_path / 'enriched.json'
    row = {'id': 1, 'type': 'message', 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
    raw.write_text(json.dumps({'id': 42, 'messages': [row]}), encoding='utf-8')
    enriched.write_text(json.dumps({'id': 42, 'messages': [{**row, 'local_asr': {'status': 'completed', 'text': 'spoken'}}]}), encoding='utf-8')
    original = cli.load_pair
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        raw.write_text(json.dumps({'id': 42, 'messages': [{**row, 'text': 'modified'}]}), encoding='utf-8')
        return result
    monkeypatch.setattr(cli, 'load_pair', mutate)
    with pytest.raises(SystemExit) as exc:
        cli.main([str(raw), '--enriched', str(enriched), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path)])
    assert exc.value.code == 2
    assert not list((tmp_path / '.telegram-wrapped-cache').glob('*.json'))

def test_cli_dictionary_change_invalidates_cache(tmp_path, monkeypatch):
    import telegram_wrapped.core.cli as cli
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'buddy'}]}), encoding='utf-8')
    dictionary = tmp_path / 'dictionary.json'
    dictionary.write_text(json.dumps({'person_aliases': {'buddy': 'person-a'}}), encoding='utf-8')
    args = [str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path), '--dictionaries', str(dictionary)]
    calls = []
    original = cli.run_analysis
    def counted(*a, **kw):
        calls.append(1)
        return original(*a, **kw)
    monkeypatch.setattr(cli, 'run_analysis', counted)
    assert cli.main(args) == 0
    assert cli.main(args) == 0
    assert len(calls) == 1
    dictionary.write_text(json.dumps({'person_aliases': {'buddy': 'person-b'}}), encoding='utf-8')
    assert cli.main(args) == 0
    assert len(calls) == 2


def test_cli_invalid_dictionary_rejected(tmp_path):
    import pytest
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}]}), encoding='utf-8')
    bad = tmp_path / 'bad.json'
    bad.write_text('{bad', encoding='utf-8')
    args = [str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path), '--dictionaries']
    for path in (bad, tmp_path / 'missing.json'):
        with pytest.raises(SystemExit):
            main(args + [str(path)])


def test_cli_includes_normative_catalog_metadata(tmp_path):
    from telegram_wrapped.core.catalog import load_catalog
    from telegram_wrapped.analytics.registry import METRIC_DEFINITIONS
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'from_id': 'a', 'date_unixtime': '1771400000', 'text': 'hello'}]}), encoding='utf-8')
    assert main([str(source), '--chat-id', '42', '--owner-id', 'a', '--output', str(tmp_path)]) == 0
    data = json.loads(next(tmp_path.glob('telegram-wrapped-*.json')).read_text(encoding='utf-8'))
    catalog = load_catalog()
    assert set(catalog) == set(METRIC_DEFINITIONS)
    assert data['metrics']['a1']['name'] == catalog['a1']['name']
    assert data['metrics']['a1']['definition'] == catalog['a1']['definition']
