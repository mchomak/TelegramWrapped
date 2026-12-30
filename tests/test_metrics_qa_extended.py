import json
from datetime import datetime

from telegram_wrapped.core.qa import verify_time_aggregates
from telegram_wrapped.core.sources import load_messages
from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.quantitative import compute_quantitative

START = datetime.fromisoformat('2025-12-01T00:00:00+03:00')
END = datetime.fromisoformat('2027-01-01T00:00:00+03:00')


def test_independent_time_aggregates_against_production(tmp_path):
    source = {'id': 7, 'messages': [
        {'id': 1, 'from_id': 'A', 'date': '2026-01-01T05:00:00'},
        {'id': 2, 'from_id': 'B', 'date': '2026-01-01T06:00:00'},
        {'id': 3, 'from_id': 'A', 'date': '2026-02-01T05:00:00'},
        {'id': 4, 'type': 'service', 'date': '2026-02-01T05:00:00'},
        {'id': 5, 'date': '2027-01-01T00:00:00'},
        {'id': 6, 'from_id': 'B'},
    ]}
    path = tmp_path / 'synthetic.json'
    path.write_text(json.dumps(source), encoding='utf-8')
    expected = verify_time_aggregates(source, start=START, end=END)
    assert expected == {'b1.by_hour': {h: (2 if h == 5 else 1 if h == 6 else 0) for h in range(24)},
                        'b2.count': 2, 'b2.dates': ['2026-01-01'],
                        'b3.by_month': {'2026-01': 2, '2026-02': 1},
                        'b3.leaders': ['2026-01'],
                        'b5.counts': {'winter': 3, 'spring': 0, 'summer': 0, 'autumn': 0}}
    metrics = compute_quantitative(AnalysisContext.from_messages(load_messages(path, '7')))
    actual = {'b1.by_hour': metrics['b1'].value['by_hour'], 'b2.count': metrics['b2'].value['count'],
              'b2.dates': metrics['b2'].value['dates'], 'b3.by_month': metrics['b3'].value['by_month'],
              'b3.leaders': metrics['b3'].value['leaders'], 'b5.counts': metrics['b5'].value['counts']}
    assert actual == expected


def test_independent_time_aggregates_empty_has_no_peak():
    expected = verify_time_aggregates({'messages': [{'id': 1}]}, start=START, end=END)
    assert expected['b2.count'] is None
    assert expected['b2.dates'] == []
    assert expected['b3.leaders'] == []
    assert expected['b3.by_month'] == {}


def test_time_aggregates_ties_and_unix_precedence():
    source = {'messages': [
        {'id': 1, 'date_unixtime': '1764536400', 'date': '2026-06-01T12:00:00'},
        {'id': 2, 'date': '2026-01-01T00:00:00'},
    ]}
    actual = verify_time_aggregates(source, start=START, end=END)
    assert actual['b2.count'] == 1
    assert actual['b2.dates'] == ['2025-12-01', '2026-01-01']
    assert actual['b3.leaders'] == ['2025-12', '2026-01']
    assert actual['b5.counts'] == {'winter': 2, 'spring': 0, 'summer': 0, 'autumn': 0}
