import json
from telegram_wrapped.core.sources import load_messages
from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.quantitative import compute_quantitative
from telegram_wrapped.analytics.media_reactions import compute_media_reactions


def test_hand_expected_raw_counts_channels_reactions_and_missing_duration(tmp_path):
    data = {'id': 7, 'type': 'personal_chat', 'messages': [
        {'id': 1, 'type': 'message', 'from_id': 'a', 'date': '2026-01-01T01:00:00', 'text': ['Hi ', {'type': 'bold', 'text': 'all'}], 'text_entities': [{'type': 'plain', 'text': 'Hi all'}], 'reactions': [{'emoji': '👍', 'count': 3, 'recent': [{'from_id': 'b', 'date': '2026-01-01T01:01:00'}]}]},
        {'id': 2, 'type': 'message', 'from_id': 'b', 'date': '2026-01-02T07:00:00', 'media_type': 'voice_message', 'duration_seconds': 60, 'text': 'ok', 'local_asr': {'status': 'completed', 'text': 'two words'}},
        {'id': 3, 'type': 'message', 'from_id': 'a', 'date': '2026-02-01T12:00:00', 'media_type': 'audio_file', 'local_asr': {'status': 'failed', 'text': 'ignored'}},
        {'id': 4, 'type': 'message', 'from_id': 'b', 'date': '2026-02-02T12:00:00', 'media_type': 'video_message', 'duration_seconds': 30},
        {'id': 5, 'type': 'service', 'date': '2026-02-02T12:00:00'},
    ]}
    path = tmp_path / 'synthetic.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    context = AnalysisContext.from_messages(load_messages(path, '7'))
    q = compute_quantitative(context)
    r = compute_media_reactions(context)
    assert q['a4'].value['including_spaces'] == 8
    assert q['a4'].value['excluding_whitespace'] == 7
    assert q['a3'].details['by_mode'] == {'written': 3, 'spoken': 2, 'combined': 5}
    assert q['b3'].value['by_month'] == {'2026-01': 2, '2026-02': 2}
    assert q['c1'].value['seconds'] == 60
    assert q['c1'].value['duration_unknown_messages'] == 1
    assert q['c1'].status == 'partial'
    assert q['c10'].value['count'] == 1
    assert q['c11'].value['duration_seconds'] == 30
    assert r['e2'].value['snapshot_total'] == 3
    assert r['e2'].value['confirmed_recent_events'] == 1


def test_unknown_reaction_snapshot_stays_unknown(tmp_path):
    data = {'id': 7, 'messages': [{'id': 1, 'type': 'message', 'date': '2026-01-01T01:00:00', 'reactions': [{'emoji': 'a', 'count': 3, 'recent': [{'from_id': 'b', 'date': '2026-01-01T01:01:00'}]}, {'emoji': 'b', 'recent': [{'from_id': 'b', 'date': '2026-01-01T01:02:00'}]}]}]}
    path = tmp_path / 'synthetic.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    value = compute_media_reactions(AnalysisContext.from_messages(load_messages(path, '7')))['e2'].value
    assert value['snapshot_total'] is None
    assert value['snapshot_known_total'] == 3
    assert value['missing_snapshot_count_rows'] == 1
    assert value['confirmed_recent_events'] == 2
