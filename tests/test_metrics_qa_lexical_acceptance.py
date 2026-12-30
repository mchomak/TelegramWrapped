from datetime import datetime
from zoneinfo import ZoneInfo

from telegram_wrapped.analytics import AnalysisConfig, AnalysisContext, Message, MessageKey
from telegram_wrapped.analytics.models import ForwardKind
from telegram_wrapped.analytics.lexical import LexicalOptions, compute_lexical
from telegram_wrapped.analytics.media_reactions import compute_media_reactions


def row(n, text='', *, actor='A', spoken='', status=None, forward=ForwardKind.NONE, kind='text', size=None):
    return Message(key=MessageKey(None, 'chat', n), actor_id=actor,
                   timestamp=datetime(2026, 1, n, 12, tzinfo=ZoneInfo('Europe/Moscow')),
                   timestamp_precision='second', message_type=kind, written_text=text if forward == ForwardKind.NONE else '', forwarded_text=text if forward != ForwardKind.NONE else '',
                   spoken_text=spoken, asr_status=status, forward_kind=forward, origin_actor_id=actor if forward == ForwardKind.OWN else None, media_size_bytes=size)


def lexical(rows, mode='combined', options=None):
    return compute_lexical(AnalysisContext.from_messages(rows, AnalysisConfig(mode=mode)), options)


def test_f1_f2_f7_forward_provenance_and_channels():
    rows = [row(1, 'red red blue', spoken='blue green', status='completed'),
            row(2, 'red gold', forward=ForwardKind.OWN),
            row(3, 'gold gold', forward=ForwardKind.OTHER),
            row(4, 'gold', forward=ForwardKind.UNKNOWN),
            row(5, '', status='pending')]
    opts = LexicalOptions(min_count=1, stopwords=frozenset())
    results = lexical(rows, options=opts)
    assert {x['term']: x['count'] for x in results['f1'].value} == {'red': 3, 'blue': 2, 'green': 1, 'gold': 1}
    assert results['f2'].value['A'][0]['per_1000_words'] == 3000 / 7
    assert results['f7'].value['written']['unique_normalized_forms'] == 3
    assert results['f7'].value['spoken']['unique_normalized_forms'] == 2
    assert results['f7'].value['combined']['unique_normalized_forms'] == 4
    assert {x['term']: x['count'] for x in lexical(rows, mode='spoken', options=opts)['f1'].value} == {'blue': 1, 'green': 1}


def test_g1_g2_g3_dictionary_counts_and_rates():
    opts = LexicalOptions(profanity_terms=frozenset({'bad'}), stopwords=frozenset())
    results = lexical([row(1, 'bad bad good'), row(2, 'bad good', actor='B')], options=opts)
    assert results['g1'].value['total_count'] == 3
    assert results['g2'].value['A'] == {'count': 2, 'per_1000_words': 2000 / 3}
    assert results['g2'].value['B'] == {'count': 1, 'per_1000_words': 500}
    assert results['g3'].value == [{'term': 'bad', 'count': 3}]
    absent = lexical([row(1, 'bad')])['g1']
    assert absent.status.value == 'unavailable' and absent.value is None


def test_h1_h2_h3_h4_sizes_and_physical_forwards():
    rows = [row(1, kind='photo', size=100), row(2, kind='video', size=None, forward=ForwardKind.OTHER),
            row(3, kind='document', size=25, forward=ForwardKind.UNKNOWN)]
    results = compute_media_reactions(AnalysisContext.from_messages(rows))
    assert results['h1'].value['count'] == 1
    assert results['h2'].value['count'] == 1
    assert results['h3'].value['known_bytes'] == 125
    assert results['h3'].value['known_size_messages'] == 2
    assert results['h3'].value['unknown_size_messages'] == 1
    assert results['h4'].value['forward_count'] == 2
    assert results['h4'].value['by_origin_kind'] == {'other': 1, 'unknown': 1}
