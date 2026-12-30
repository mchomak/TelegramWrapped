from datetime import datetime, timedelta, timezone

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.habits import compute_habits
from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow, Message, MessageKey


def test_response_metrics_count_59_seconds_but_not_60_seconds():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    messages = [
        Message(key=MessageKey(None, 'pair', mid), actor_id=actor, chat_type='personal',
                timestamp=start + timedelta(seconds=second), timestamp_precision='second')
        for mid, actor, second in [(1, 'A', 0), (2, 'B', 59), (3, 'A', 119)]
    ]
    config = AnalysisConfig(timezone='UTC', period_start=start, period_end=end,
                            chat_coverage={'pair': CoverageWindow(start, end, 'synthetic', True)})
    results = compute_habits(AnalysisContext.from_messages(messages, config))
    # Two responses: 59 and 60 seconds. Their median is 59.5; only the first is <60.
    assert results['d3'].value['median_seconds'] == 59.5
    assert results['d3'].value['observations'] == 2
    assert results['d4'].value['fast_count'] == 1
    assert results['d4'].value['eligible_count'] == 2
    assert results['d4'].value['fraction'] == 0.5
    assert results['d5'].value['max_seconds'] == 60
    assert results['d3'].value['by_actor']['B']['median_seconds'] == 59
    assert results['d3'].value['by_actor']['B']['observations'] == 1
    assert results['d3'].value['by_actor']['B']['by_kind']['implicit']['median_seconds'] == 59
    assert results['d3'].value['by_actor']['A']['median_seconds'] == 60
    assert results['d3'].value['by_actor']['A']['observations'] == 1
    assert results['d3'].value['by_actor']['A']['by_kind']['implicit']['median_seconds'] == 60
