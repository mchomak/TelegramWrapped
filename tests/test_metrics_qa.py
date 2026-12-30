from datetime import datetime
import pytest
from telegram_wrapped.core.qa import verify_source, compare_counts

START = datetime.fromisoformat('2025-12-01T00:00:00+03:00')
END = datetime.fromisoformat('2027-01-01T00:00:00+03:00')


def test_independent_counts_period_service_identity_and_unix_precedence():
    source = {'messages': [
        {'id': 1, 'type': 'message', 'from_id': 'A', 'date_unixtime': '1764536400', 'date': '2025-12-01T12:00:00', 'text': 'hello'},
        {'id': 2, 'type': 'message', 'from_id': 'B', 'date': '2026-02-01T01:02:03', 'media_type': 'voice_message'},
        {'id': 3, 'type': 'message', 'date': '2027-01-01T00:00:00'},
        {'id': 4, 'type': 'service', 'date': '2026-01-01T00:00:00'},
        {'id': 5, 'type': 'message', 'from_id': 'A'},
    ]}
    result = verify_source(source, start=START, end=END, timezone_name='Europe/Moscow')
    assert result['counts'] == {'a1': 3, 'a10': 2, 'b6': 2, 'b9': 0, 'dated': 2, 'c3.voice_message': 1, 'c3.audio': 0}
    assert result['actor_counts'] == {'A': 2, 'B': 1}
    assert result['diagnostics'] == {'undated': 1, 'date_mismatch': 1, 'excluded_service': 1, 'outside_period': 1}
    assert compare_counts(result, {'a1': 4, 'a10': 2, 'b6': 2, 'b9': 0, 'dated': 2, 'c3.voice_message': 1, 'c3.audio': 0}) == {'checked': 7, 'mismatch_ids': ['a1'], 'missing_ids': []}


def test_full_account_requires_explicit_id_and_duplicates_fail_closed():
    chat = {'id': 9, 'messages': [{'id': 1}, {'id': 1}]}
    source = {'chats': {'list': [chat]}}
    with pytest.raises(ValueError, match='chat_selection_required'):
        verify_source(source, start=START, end=END)
    with pytest.raises(ValueError, match='duplicate_or_missing_id'):
        verify_source(source, chat_id=9, start=START, end=END)


def test_preflight_is_allowlisted_and_does_not_reveal_source_details():
    from telegram_wrapped.core.qa import preflight
    assert preflight({'name': 'private', 'id': 123, 'messages': []}) == {'schema': 'single', 'chat_count': 1, 'owner_selection_needed': True}
    assert preflight({'chats': {'list': [{'name': 'private'}]}}) == {'schema': 'full', 'chat_count': 1, 'owner_selection_needed': True}


def test_synthetic_independent_counts_against_production(tmp_path):
    import json
    from telegram_wrapped.core.sources import load_messages
    from telegram_wrapped.analytics.context import AnalysisContext
    from telegram_wrapped.analytics.quantitative import compute_quantitative
    data = {'id': 7, 'messages': [
        {'id': 1, 'type': 'message', 'from_id': 'A', 'date': '2025-12-01T00:00:00'},
        {'id': 2, 'type': 'message', 'from_id': 'B', 'date': '2026-01-01T01:02:03', 'media_type': 'audio_file'},
        {'id': 3, 'type': 'service', 'date': '2026-01-01T01:00:00'},
        {'id': 4, 'type': 'message', 'date': '2027-01-01T00:00:00'},
    ]}
    path = tmp_path / 'synthetic.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    expected = verify_source(data, start=START, end=END)
    metrics = compute_quantitative(AnalysisContext.from_messages(load_messages(path, '7')))
    actual = {'a1': metrics['a1'].value, 'a10': metrics['a10'].value,
              'b6': metrics['b6'].value['night_count'], 'b9': metrics['b9'].value['morning_count'], 'dated': metrics['b6'].value['dated_count'], 'c3.voice_message': metrics['c3'].value['voice_message'], 'c3.audio': metrics['c3'].value['audio']}
    assert compare_counts(expected, actual) == {'checked': 7, 'mismatch_ids': [], 'missing_ids': []}


def test_comparison_rejects_untrusted_metric_names():
    with pytest.raises(ValueError, match='invalid_expected_counts'):
        compare_counts({'counts': {'private text': 1}}, {})


def test_pair_validation_requires_all_original_fields_and_same_ids():
    from telegram_wrapped.core.qa import validate_pair
    raw = {'id': 8, 'messages': [{'id': 1, 'text': 'a'}, {'id': 2, 'text': 'b'}]}
    enriched = {'id': 8, 'messages': [{'id': 2, 'text': 'b', 'local_asr': {'text': 'private'}}, {'id': 1, 'text': 'a'}]}
    assert validate_pair(raw, enriched) == {'matched': 2}
    enriched['messages'][1]['text'] = 'different'
    with pytest.raises(ValueError, match='pair_mismatch'):
        validate_pair(raw, enriched)


def test_private_sampling_is_repeatable_and_never_goes_in_summary():
    from telegram_wrapped.core.qa import sample_private
    source = {'messages': [{'id': i, 'from_id': str(i % 2), 'date': f'2026-0{1+i%2}-01T00:00:00', 'media_type': 'voice_message' if i % 3 == 0 else None, 'text': 'private'} for i in range(1, 15)]}
    first = sample_private(source, seed=42, limit=6)
    assert first == sample_private(source, seed=42, limit=6)
    assert len(first) == 6
    assert {row['from_id'] for row in first} == {'0', '1'}


def test_cli_preflight_does_not_echo_path_or_invalid_input(tmp_path):
    import json
    import os
    import subprocess
    import sys
    path = tmp_path / 'private-name.json'
    path.write_text(json.dumps({'id': 'private-id', 'messages': []}), encoding='utf-8')
    env = dict(os.environ, PYTHONPATH='src')
    result = subprocess.run([sys.executable, '-m', 'telegram_wrapped.core.qa', '--preflight', str(path)], capture_output=True, text=True, env=env)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {'schema': 'single', 'chat_count': 1, 'owner_selection_needed': True}
    assert 'private' not in result.stdout + result.stderr
    path.write_text('private invalid', encoding='utf-8')
    result = subprocess.run([sys.executable, '-m', 'telegram_wrapped.core.qa', '--preflight', str(path)], capture_output=True, text=True, env=env)
    assert result.returncode != 0
    assert json.loads(result.stdout) == {'error': 'preflight_failed'}
    assert not result.stderr


def test_sampling_zero_and_invalid_ids_are_rejected():
    from telegram_wrapped.core.qa import sample_private
    assert sample_private({'messages': [{'id': 1}]}, seed=1, limit=0) == []
    for ident in ('', 1.2):
        with pytest.raises(ValueError, match='duplicate_or_missing_id'):
            verify_source({'messages': [{'id': ident}]}, start=START, end=END)


def test_absent_input_without_declared_coverage_is_not_confirmed_zero():
    from telegram_wrapped.core.runner import run_analysis
    results = run_analysis([])
    for metric_id in ('e2', 'f1', 'g6', 'h1'):
        assert results[metric_id].status == 'unavailable'
        assert results[metric_id].value is None


def test_declared_empty_coverage_preserves_confirmed_zero():
    from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow
    from telegram_wrapped.core.runner import run_analysis
    config = AnalysisConfig(chat_coverage={'synthetic': CoverageWindow(START, END, complete=True)})
    results = run_analysis([], config)
    assert results['e2'].status == 'computed'
    assert results['e2'].value['snapshot_total'] == 0


def test_independent_time_buckets_use_local_half_open_boundaries():
    rows = [{'id': i, 'type': 'message', 'date': f'2026-02-01T{hour}:00:00'} for i, hour in enumerate(('00', '05', '06', '11', '12'), 1)]
    result = verify_source({'messages': rows}, start=START, end=END)
    assert result['counts']['b6'] == 2
    assert result['counts']['b9'] == 2
    assert result['counts']['dated'] == 5


def test_full_verify_writes_private_report_and_returns_only_allowlisted_summary(tmp_path, monkeypatch):
    import json
    from telegram_wrapped.core import qa
    private = tmp_path / 'data_local' / 'qa_reports'
    monkeypatch.setattr(qa, '_PRIVATE_ROOT', private)
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 7, 'name': 'private name', 'messages': [{'id': 1, 'type': 'message', 'date': '2026-01-01T01:00:00', 'from_id': 'secret-id', 'text': 'secret-text'}]}), encoding='utf-8')
    summary = qa.verify_file(source)
    assert summary == {'checked': 7, 'mismatch_ids': [], 'missing_ids': [], 'sample_count': 1, 'owner_checks': 'awaiting_review'}
    assert 'secret' not in str(summary)
    reports = list(private.glob('*/report.json'))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding='utf-8'))
    assert report['sample'][0]['text'] == 'secret-text'
    assert report['expected']['actor_counts'] == {'secret-id': 1}
    import os
    if os.name == 'nt':
        import subprocess
        script = r'''$ErrorActionPreference='Stop'
$sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$dir=Get-Acl -LiteralPath $env:TW_TEST_QA_DIR
$file=Get-Acl -LiteralPath $env:TW_TEST_QA_FILE
if (-not $dir.AreAccessRulesProtected) { exit 1 }
foreach ($acl in @($dir,$file)) {
 $allows=@($acl.GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier]) | Where-Object { $_.AccessControlType -eq 'Allow' })
 if ($allows.Count -eq 0) { exit 2 }
 foreach ($rule in $allows) { if ($rule.IdentityReference.Value -ne $sid) { exit 3 } }
}
'''
        env = dict(os.environ, TW_TEST_QA_DIR=str(reports[0].parent), TW_TEST_QA_FILE=str(reports[0]))
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', '-'], input=script, text=True, env=env, capture_output=True)
        assert result.returncode == 0
        assert not list(reports[0].parent.glob('*.tmp'))


def test_full_verify_refuses_symlinked_report_root(tmp_path, monkeypatch):
    from telegram_wrapped.core import qa
    target = tmp_path / 'other'
    target.mkdir()
    link = tmp_path / 'link'
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip('symlink creation is unavailable')
    monkeypatch.setattr(qa, '_PRIVATE_ROOT', link / 'qa_reports')
    source = tmp_path / 'source.json'
    source.write_text('{"id":7,"messages":[]}', encoding='utf-8')
    with pytest.raises(ValueError, match='unsafe_report_root|private_acl_unavailable'):
        qa.verify_file(source)
    assert not list(target.iterdir())


def test_windows_private_report_fails_closed(tmp_path, monkeypatch):
    import os
    import json
    from telegram_wrapped.core import qa
    if os.name != 'nt':
        pytest.skip('Windows-only guard')
    private = tmp_path / 'reports'
    monkeypatch.setattr(qa, '_PRIVATE_ROOT', private)
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 1, 'messages': []}), encoding='utf-8')
    def fail(*args, **kwargs):
        raise ValueError('private_acl_unavailable')
    monkeypatch.setattr(qa, '_windows_private_acl', fail)
    with pytest.raises(ValueError, match='private_acl_unavailable'):
        qa.verify_file(source)
    assert not list(private.rglob('*.json'))


def test_verify_cli_redacts_failures_and_reports_pair_mismatch(tmp_path, monkeypatch, capsys):
    import json
    from telegram_wrapped.core import qa
    monkeypatch.setattr(qa, '_PRIVATE_ROOT', tmp_path / 'data_local' / 'qa_reports')
    raw = tmp_path / 'secret-raw.json'
    enriched = tmp_path / 'secret-enriched.json'
    raw.write_text(json.dumps({'id': 7, 'messages': [{'id': 1, 'text': 'private'}]}), encoding='utf-8')
    enriched.write_text(json.dumps({'id': 7, 'messages': [{'id': 1, 'text': 'changed'}]}), encoding='utf-8')
    assert qa._main(['--verify', str(enriched), '--raw', str(raw)]) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {'error': 'verification_failed'}
    assert captured.err == ''
    assert not qa._PRIVATE_ROOT.exists()


def test_verify_summary_never_writes_or_prints_private_strings(tmp_path, monkeypatch, capsys):
    import json
    from telegram_wrapped.core import qa
    monkeypatch.setattr(qa, '_PRIVATE_ROOT', tmp_path / 'private-reports')
    source = tmp_path / 'secret-path.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 2, 'type': 'message', 'text': 'private-text', 'from_id': 'private-id'}]}), encoding='utf-8')
    assert qa._main(['--verify-summary', str(source)]) == 0
    result = capsys.readouterr()
    assert 'private' not in result.out + result.err
    assert json.loads(result.out)['checked'] == 7
    assert not qa._PRIVATE_ROOT.exists()


def test_private_session_sample_respects_gap_and_seed():
    from telegram_wrapped.core.qa import sample_sessions_private
    rows = [{'id': 1, 'date': '2026-01-01T00:00:00'}, {'id': 2, 'date': '2026-01-01T02:59:59'}, {'id': 3, 'date': '2026-01-01T05:59:59'}, {'id': 4}]
    source = {'messages': rows}
    sessions = sample_sessions_private(source, seed=7, limit=20)
    assert sessions == sample_sessions_private(source, seed=7, limit=20)
    assert sorted(len(s) for s in sessions) == [1, 2]
    assert all(row['id'] != 4 for session in sessions for row in session)
