from datetime import datetime, timedelta, timezone

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.habits import compute_habits
from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow, Message, MessageKey


def test_session_boundary_and_turn_counts_on_hand_calculated_chat():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=3)
    base = start + timedelta(hours=1)
    # First session: A,A,B (0,10,20); exactly 3 hours later starts B,A.
    rows = [Message(key=MessageKey(None, 'pair', i), actor_id=actor, chat_type='personal',
                    timestamp=base + timedelta(seconds=seconds), timestamp_precision='second')
            for i, actor, seconds in [(1, 'A', 0), (2, 'A', 10), (3, 'B', 20),
                                      (4, 'B', 10820), (5, 'A', 10830)]]
    config = AnalysisConfig(timezone='UTC', period_start=start, period_end=end,
                            chat_coverage={'pair': CoverageWindow(start, end, 'synthetic', True)})
    result = compute_habits(AnalysisContext.from_messages(rows, config))
    assert result['d1'].value['by_actor'] == {'A': 1, 'B': 1}
    assert result['d2'].value['by_actor'] == {'A': 1, 'B': 1}
    assert result['d6'].value['maximum_messages'] == 2
    assert result['d7'].value['by_actor']['A']['multi_message_turns'] == 1
    assert result['d7'].value['by_actor']['A']['turn_count'] == 2
    assert result['d7'].value['by_actor']['A']['fraction'] == 0.5
    assert result['d8'].value['session_count'] == 2
    assert result['d9'].value['duration_seconds'] == 20
    assert result['d10'].value['message_count'] == 3
    assert result['d11'].value['longest_streak_days'] == 1
    assert result['d12'].value['max_internal_gap_seconds'] == 10800
    assert result['d13'].value['by_actor'] == {}
    assert result['d14'].value['reply_count'] == 0
