"""Independent synthetic checks for e2 raw Telegram snapshot counts."""
import json

import pytest

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.media_reactions import compute_media_reactions
from telegram_wrapped.core.sources import load_messages


def raw_snapshot(rows):
    # This fixture contract has at most one row per reaction key and message.
    counts = []
    missing = 0
    for message in rows:
        for reaction in message.get('reactions', []):
            if not (reaction.get('emoji') or reaction.get('document_id')):
                continue
            count = reaction.get('count')
            if type(count) is int and count >= 0:
                counts.append(count)
            else:
                missing += 1
    return {'snapshot_known_total': sum(counts),
            'snapshot_total': None if missing else sum(counts),
            'missing_snapshot_count_rows': missing}


@pytest.mark.parametrize(('reactions', 'known', 'total', 'missing', 'recent'), [
    ([{'emoji': 'heart', 'count': 3, 'recent': [
        {'from_id': 'A', 'date': '2026-01-01T10:00:01'},
        {'from_id': 'B', 'date': '2026-01-01T10:00:02'}]},
      {'document_id': '123', 'count': 2}], 5, 5, 0, 2),
    ([{'emoji': 'heart', 'count': 3, 'recent': [
        {'from_id': 'A', 'date': '2026-01-01T10:00:01'}]},
      {'emoji': 'star', 'recent': [{'from_id': 'B', 'date': '2026-01-01T10:00:02'}]}], 3, None, 1, 2),
    ([{'emoji': 'heart', 'count': 0}, {'emoji': 'star', 'count': True}], 0, None, 1, 0),
])
def test_e2_snapshot_from_raw_does_not_add_recent(tmp_path, reactions, known, total, missing, recent):
    rows = [{'id': 1, 'type': 'message', 'from_id': 'A', 'date': '2026-01-01T10:00:00', 'reactions': reactions}]
    expected = raw_snapshot(rows)
    assert expected == {'snapshot_known_total': known, 'snapshot_total': total, 'missing_snapshot_count_rows': missing}
    source = tmp_path / 'synthetic.json'
    source.write_text(json.dumps({'id': 7, 'messages': rows}), encoding='utf-8')
    metric = compute_media_reactions(AnalysisContext.from_messages(load_messages(source, '7')))['e2']
    assert {key: metric.value[key] for key in expected} == expected
    assert metric.value['confirmed_recent_events'] == recent
    if missing:
        assert metric.status.value == 'partial'
