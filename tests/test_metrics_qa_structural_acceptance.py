import json

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.quantitative import compute_quantitative
from telegram_wrapped.analytics.media_reactions import compute_media_reactions
from telegram_wrapped.analytics.responses import analyze_responses
from telegram_wrapped.core.sources import load_messages


def test_known_denominators_missing_duration_and_night_shares(tmp_path):
    data = {'id': 7, 'type': 'personal_chat', 'messages': [
        {'id': 1, 'from_id': 'A', 'date': '2026-01-01T01:00:00', 'media_type': 'voice_message', 'duration_seconds': 30},
        {'id': 2, 'from_id': 'A', 'date': '2026-01-01T02:00:00', 'media_type': 'voice_message'},
        {'id': 3, 'from_id': 'B', 'date': '2026-01-02T12:00:00', 'text': 'x'},
        {'id': 4, 'from_id': 'B', 'date': '2026-01-02T13:00:00', 'text': 'y'},
    ]}
    path = tmp_path / 'synthetic.json'
    path.write_text(json.dumps(data), encoding='utf8')
    result = compute_quantitative(AnalysisContext.from_messages(load_messages(path, '7')))
    assert result['a2'].value['by_actor'] == {'A': 50, 'B': 50}
    assert result['a6'].value['messages_per_active_day'] == 2
    assert result['b7'].value['by_actor']['A'] == {'night_count': 2, 'share_of_night': 1, 'share_of_actor_messages': 1}
    assert result['c5'].value['mean_seconds'] == 30
    assert result['c5'].value['known_duration_count'] == 1
    assert result['c5'].status == 'partial'
    assert result['c16'].value['by_actor']['A']['voice_fraction'] == 1
    assert result['c16'].value['by_actor']['B']['voice_fraction'] == 0


def test_reaction_snapshot_tie_and_sticker_unknown_identity(tmp_path):
    data = {'id': 7, 'messages': [
        {'id': 1, 'from_id': 'A', 'date': '2026-01-01T01:00:00', 'reactions': [{'emoji': 'x', 'count': 2}, {'emoji': 'y', 'count': 2}]},
        {'id': 2, 'from_id': 'B', 'date': '2026-01-01T01:00:01', 'media_type': 'sticker'},
    ]}
    path = tmp_path / 'synthetic.json'
    path.write_text(json.dumps(data), encoding='utf8')
    result = compute_media_reactions(AnalysisContext.from_messages(load_messages(path, '7')))
    assert {item['key']: item['count'] for item in result['e1'].value['top']} == {'x': 2, 'y': 2}
    assert result['e10'].value['unknown_identity_sends'] == 1
    assert result['e10'].value['known_identity_sends'] == 0
    assert result['e11'].value['count'] == 1


def test_group_messages_do_not_create_implicit_responses():
    from datetime import datetime, timedelta, timezone
    from telegram_wrapped.analytics.models import AnalysisConfig, Message, MessageKey

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    config = AnalysisConfig(timezone='UTC', period_start=start, period_end=start + timedelta(days=1))
    messages = [Message(key=MessageKey(None, 'group', i), actor_id=actor, chat_type='group',
                        timestamp=start + timedelta(seconds=seconds), timestamp_precision='second')
                for i, actor, seconds in [(1, 'A', 0), (2, 'B', 10)]]
    result = analyze_responses(messages, config)
    assert result.selected == ()
    assert any(item.reason == 'implicit_disabled_for_group' for item in result.exclusions)
