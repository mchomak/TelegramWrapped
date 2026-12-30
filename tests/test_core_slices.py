from datetime import datetime, timezone
from telegram_wrapped.analytics.models import AnalysisConfig, Message, MessageKey
from telegram_wrapped.core.slices import calculate_slices


def test_author_month_preserves_chat_and_unknown():
    messages = [Message(MessageKey(None, 'c', i), actor_id=actor, timestamp=datetime.fromisoformat(date).replace(tzinfo=timezone.utc), timestamp_precision='second', message_type='text', written_text=text) for i, actor, date, text in [(1,'a','2026-01-01T10:00:00','one two'), (2,'b','2026-01-02T10:00:00','hello'), (3,'a','2026-02-01T10:00:00','again')]]
    config = AnalysisConfig(owner_id='a', mode='written')
    jan = calculate_slices(messages, config, author_id='a', month='2026-01')
    assert jan['a1'].value == 1
    assert jan['d1'].value is None
    assert jan['d1'].status == 'not_applicable'
    assert calculate_slices(messages, config, author_id='a')['a3'].value == 3
    assert calculate_slices(messages, config, author_id='absent')['a1'].status == 'unavailable'


def test_modes_use_separate_corpora():
    message = Message(MessageKey(None, 'c', 1), actor_id='a', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message', written_text='one', spoken_text='two three', asr_status='completed')
    base = dict(owner_id='a')
    assert calculate_slices([message], AnalysisConfig(**base, mode='written'), author_id='a')['a3'].value == 1
    assert calculate_slices([message], AnalysisConfig(**base, mode='spoken'), author_id='a')['a3'].value == 2
    assert calculate_slices([message], AnalysisConfig(**base, mode='combined'), author_id='a')['a3'].value == 3


def test_absent_month_is_unknown_and_invalid_month_rejected():
    import pytest
    config = AnalysisConfig(owner_id='a')
    assert calculate_slices([], config, month='2026-03')['a1'].value is None
    assert calculate_slices([], config, month='2026-03')['a1'].status == 'unavailable'
    with pytest.raises(ValueError):
        calculate_slices([], config, month='2026-13')


def test_slices_support_explicit_dictionaries():
    from telegram_wrapped.analytics.lexical import LexicalOptions
    config = AnalysisConfig(owner_id='a')
    messages = [Message(MessageKey(None, 'synthetic', 1), actor_id='a', message_type='text', written_text='buddy')]
    without = calculate_slices(messages, config)
    with_dictionary = calculate_slices(messages, config, lexical_options=LexicalOptions(person_aliases={'buddy': 'person'}))
    assert without['i9'].status == 'unavailable'
    assert with_dictionary['i9'].status != 'unavailable'


def test_a2_author_group_denominator_and_unknown():
    messages = [Message(MessageKey(None, 'g', i), actor_id=actor, chat_type='group', timestamp=datetime(2026, 1, i, tzinfo=timezone.utc), timestamp_precision='second', message_type='text', written_text='x') for i, actor in enumerate(['a', 'a', 'b', 'c', None], 1)]
    for mode in ('written', 'spoken', 'combined'):
        result = calculate_slices(messages, AnalysisConfig(owner_id='a', mode=mode), author_id='a')['a2']
        assert result.value == 40
        assert result.numerator == 2
        assert result.denominator == 5
        assert result.details['unknown_author_messages'] == 1
        assert result.status == 'partial'
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='missing')['a2'].status == 'unavailable'
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='unknown')['a2'].status == 'unavailable'
    empty = calculate_slices([], AnalysisConfig(owner_id='a'), author_id='a')['a2']
    assert empty.value is None and empty.status == 'unavailable'


def test_audio_duration_slices_use_sender_and_preserve_unknown_coverage():
    messages = [
        Message(MessageKey(None, 'g', 1), actor_id='a', chat_type='group', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message', duration_seconds=1800),
        Message(MessageKey(None, 'g', 2), actor_id='a', chat_type='group', timestamp=datetime(2026, 1, 2, tzinfo=timezone.utc), timestamp_precision='second', message_type='audio', duration_seconds=900),
        Message(MessageKey(None, 'g', 3), actor_id='a', chat_type='group', timestamp=datetime(2026, 1, 3, tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message'),
        Message(MessageKey(None, 'g', 4), actor_id='b', chat_type='group', timestamp=datetime(2026, 1, 4, tzinfo=timezone.utc), timestamp_precision='second', message_type='audio', duration_seconds=600),
        Message(MessageKey(None, 'g', 5), actor_id='a', chat_type='group', timestamp=datetime(2026, 1, 5, tzinfo=timezone.utc), timestamp_precision='second', message_type='video_message', duration_seconds=3600),
    ]
    for mode in ('written', 'spoken', 'combined'):
        sliced = calculate_slices(messages, AnalysisConfig(owner_id='a', mode=mode), author_id='a')
        assert sliced['c1'].value == 0.75 and sliced['c1'].units == 'hours'
        assert sliced['c1'].numerator == 2700 and sliced['c1'].denominator is None
        assert sliced['c2'].value == 2700 and sliced['c2'].units == 'seconds'
        assert sliced['c1'].status == sliced['c2'].status == 'partial'
        assert 'sender' in sliced['c2'].details['speaker_identity']
        assert sliced['c1'].evidence == sliced['c2'].evidence == ()
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='missing')['c1'].value is None
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='unknown')['c2'].status == 'unavailable'
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='a', month='2026-01')['c1'].status == 'not_applicable'


def test_audio_duration_slice_no_known_duration_is_not_zero():
    message = Message(MessageKey(None, 'g', 1), actor_id='a', chat_type='group', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message')
    results = calculate_slices([message], AnalysisConfig(owner_id='a'), author_id='a')
    assert results['c1'].value is None and results['c1'].status == 'unavailable'
    assert results['c2'].value is None and results['c2'].status == 'unavailable'


def test_audio_duration_slice_real_zero_and_unknown_identity_collision():
    messages = [
        Message(MessageKey(None, 'g', 1), actor_id='a', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='audio', duration_seconds=0),
        Message(MessageKey(None, 'g', 2), actor_id=None, timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='audio', duration_seconds=7),
        Message(MessageKey(None, 'g', 3), actor_id='unknown', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='audio', duration_seconds=13),
    ]
    result = calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='a')
    assert result['c1'].value == 0 and result['c2'].value == 0
    collision = calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='unknown')
    assert collision['c1'].value is None and collision['c2'].status == 'unavailable'


def test_ambiguous_unknown_author_never_projects_counts_or_words():
    messages = [Message(MessageKey(None, 'g', i), actor_id=actor, timestamp=datetime(2026, 1, i, tzinfo=timezone.utc), timestamp_precision='second', message_type='text', written_text='one') for i, actor in enumerate((None, 'unknown'), 1)]
    config = AnalysisConfig(owner_id='other')
    for month in (None, '2026-01'):
        result = calculate_slices(messages, config, author_id='unknown', month=month)
        assert result['a1'].value is None and result['a1'].status == 'unavailable'
    assert calculate_slices(messages, config, author_id='unknown')['a3'].status == 'unavailable'


def test_voice_count_and_mean_by_sender_with_incomplete_durations():
    messages = [Message(MessageKey(None, 'g', i), actor_id=actor, chat_type='group', timestamp=datetime(2026, 1, i, tzinfo=timezone.utc), timestamp_precision='second', message_type=kind, duration_seconds=duration) for i, actor, kind, duration in [(1,'a','voice_message',0), (2,'a','voice_message',None), (3,'a','audio',30), (4,'b','voice_message',90), (5,None,'voice_message',60)]]
    results = calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='a')
    assert results['c3'].value == {'voice_message': 2, 'audio': 1}
    assert results['c3'].units == 'messages'
    assert results['c5'].value == 0 and results['c5'].units == 'seconds'
    assert results['c5'].numerator == 0 and results['c5'].denominator == 1
    assert results['c5'].status == 'partial'
    assert 'speaker' in results['c5'].details['speaker_identity']
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='missing')['c3'].status == 'unavailable'
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='unknown')['c5'].status == 'unavailable'
    assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='a', month='2026-01')['c5'].status == 'not_applicable'


def test_voice_mean_without_known_duration_is_unavailable():
    message = Message(MessageKey(None, 'g', 1), actor_id='a', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message')
    result = calculate_slices([message], AnalysisConfig(owner_id='a'), author_id='a')
    assert result['c3'].value == {'voice_message': 1, 'audio': 0}
    assert result['c5'].value is None and result['c5'].status == 'unavailable'


def test_round_count_and_sender_voice_fraction_in_group():
    messages = [Message(MessageKey(None, 'g', i), actor_id=actor, chat_type='group', timestamp=datetime(2026,1,i,tzinfo=timezone.utc), timestamp_precision='second', message_type=kind) for i, actor, kind in [(1,'a','video_message'), (2,'a','voice_message'), (3,'a','text'), (4,'b','text'), (5,None,'video_message')]]
    config = AnalysisConfig(owner_id='a')
    result = calculate_slices(messages, config, author_id='a')
    assert result['c10'].value == 1 and result['c10'].units == 'video_messages'
    assert result['c16'].value == 1 / 3 and result['c16'].numerator == 1 and result['c16'].denominator == 3
    assert result['c16'].details['video_message_fraction'] == 1 / 3
    assert calculate_slices(messages, config, author_id='b')['c16'].value == 0
    assert calculate_slices(messages, config, author_id='b')['c10'].status == 'unavailable'
    assert calculate_slices(messages, config, author_id='unknown')['c16'].status == 'unavailable'
    assert calculate_slices(messages, config, author_id='a', month='2026-01')['c10'].status == 'not_applicable'


def test_author_written_characters_and_spoken_words():
    messages = [Message(MessageKey(None, 'g', 1), actor_id='a', chat_type='group', timestamp=datetime(2026,1,1,tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message', written_text='a b', spoken_text='one two', asr_status='completed'), Message(MessageKey(None, 'g', 2), actor_id='b', chat_type='group', timestamp=datetime(2026,1,2,tzinfo=timezone.utc), timestamp_precision='second', message_type='voice_message', asr_status='failed'), Message(MessageKey(None, 'g', 3), actor_id=None, chat_type='group', timestamp=datetime(2026,1,3,tzinfo=timezone.utc), timestamp_precision='second', message_type='text', written_text='unknown')]
    config = AnalysisConfig(owner_id='a')
    result = calculate_slices(messages, config, author_id='a')
    assert result['a4'].value == 3 and result['a4'].units == 'unicode_code_points'
    assert result['c6'].value == 2 and result['c6'].units == 'words'
    assert result['c6'].status == 'partial' and result['c6'].denominator is None
    assert calculate_slices(messages, config, author_id='unknown')['a4'].status == 'unavailable'
    assert calculate_slices(messages, config, author_id='missing')['c6'].status == 'unavailable'
    assert calculate_slices(messages, config, author_id='a', month='2026-01')['c6'].status == 'not_applicable'


def test_author_lexical_slices_use_ranked_results_and_exclude_foreign_forwards():
    from telegram_wrapped.analytics.lexical import LexicalOptions
    from telegram_wrapped.analytics.models import ForwardKind

    def message(number, actor, **fields):
        return Message(MessageKey(None, 'g', number), actor_id=actor, chat_type='group',
                       timestamp=datetime(2026, 1, number, tzinfo=timezone.utc),
                       timestamp_precision='second', message_type='text', **fields)

    messages = [message(1, 'a', written_text='apple apple rude'),
                message(2, 'b', written_text='banana rude rude'),
                message(3, 'a', forward_kind=ForwardKind.OTHER,
                        origin_actor_id='third', forwarded_text='rude rude rude')]
    options = LexicalOptions(min_count=1, profanity_terms=frozenset({'rude'}))
    result = calculate_slices(messages, AnalysisConfig(owner_id='a', mode='written'),
                              author_id='a', lexical_options=options)
    assert [(row['term'], row['count']) for row in result['f2'].value] == [('apple', 2), ('rude', 1)]
    assert result['f2'].value[0]['per_1000_words'] == 2000 / 3
    assert result['f2'].status == 'partial'
    assert result['g1'].value == 1 and result['g1'].units == 'matches'
    assert result['g1'].status == 'partial' and result['g1'].denominator is None
    assert result['g1'].evidence == ()
    assert any('dictionary' in warning for warning in result['g1'].warnings)
    assert result['f2'].scope['mode'] == result['g1'].scope['mode'] == 'written'
    assert result['f2'].value[0]['examples'] == [messages[0].key]
    other = calculate_slices(messages, AnalysisConfig(owner_id='a', mode='written'),
                             author_id='b', lexical_options=options)
    assert other['g1'].value == 2
    assert [(row['term'], row['count']) for row in other['f2'].value] == [('rude', 2), ('banana', 1)]
    for metric_id in ('f2', 'g1'):
        assert calculate_slices(messages, AnalysisConfig(owner_id='a'), author_id='a',
                                month='2026-01', lexical_options=options)[metric_id].status == 'not_applicable'


def test_author_lexical_slices_missing_unknown_empty_rankings_and_spoken_mode():
    from telegram_wrapped.analytics.lexical import LexicalOptions

    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    messages = [Message(MessageKey(None, 'g', 1), actor_id='a', timestamp=timestamp,
                        timestamp_precision='second', message_type='voice_message',
                        written_text='apple', spoken_text='rude rude', asr_status='completed'),
                Message(MessageKey(None, 'g', 2), actor_id='b', timestamp=timestamp,
                        timestamp_precision='second', message_type='voice_message', asr_status='failed'),
                Message(MessageKey(None, 'g', 3), actor_id=None, timestamp=timestamp,
                        timestamp_precision='second', message_type='text', written_text='rude'),
                Message(MessageKey(None, 'g', 4), actor_id='unknown', timestamp=timestamp,
                        timestamp_precision='second', message_type='text', written_text='rude')]
    config = AnalysisConfig(owner_id='a', mode='spoken')
    options = LexicalOptions(min_count=3, profanity_terms=frozenset({'rude'}))
    result = calculate_slices(messages, config, author_id='a', lexical_options=options)
    assert result['f2'].value == [] and result['f2'].status == 'partial'
    assert result['g1'].value == 2 and result['g1'].status == 'partial'
    for actor in ('b', 'missing', 'unknown'):
        result = calculate_slices(messages, config, author_id=actor, lexical_options=options)
        assert result['f2'].value is None and result['f2'].status == 'unavailable'
        assert result['g1'].value is None and result['g1'].status == 'unavailable'
    no_dictionary = calculate_slices(messages, config, author_id='a',
                                     lexical_options=LexicalOptions(min_count=1))['g1']
    assert no_dictionary.value is None and no_dictionary.status == 'unavailable'
    no_match = calculate_slices(messages, AnalysisConfig(owner_id='a', mode='written'),
                                 author_id='a', lexical_options=options)['g1']
    assert no_match.value is None and no_match.status == 'unavailable'
    combined = calculate_slices(messages, AnalysisConfig(owner_id='a', mode='combined'),
                                author_id='a', lexical_options=options)
    assert combined['g1'].value == 2 and combined['g1'].scope['mode'] == 'combined'

def test_media_metrics_include_evidence_without_identity():
    from telegram_wrapped.core.runner import run_analysis
    kinds = ['voice_message', 'video_message', 'sticker', 'animation']
    messages = [Message(MessageKey(None, 'c', i), actor_id='a', timestamp=datetime(2026, 1, i, tzinfo=timezone.utc), timestamp_precision='second', message_type=kind) for i, kind in enumerate(kinds, 1)]
    result = run_analysis(messages, AnalysisConfig(owner_id='a'))
    for metric, index in [('c3', 0), ('c10', 1), ('e11', 2), ('e13', 3)]:
        assert messages[index].key in result[metric].evidence

def test_response_sender_slices_keep_other_party_context():
    messages = [Message(MessageKey(None, 'c', i), actor_id=actor, chat_type='personal', timestamp=datetime(2026, 1, 1, 12, minute, tzinfo=timezone.utc), timestamp_precision='second', message_type='text', written_text='x') for i, (actor, minute) in enumerate([('a', 0), ('b', 1), ('a', 3), ('b', 4)], 1)]
    config = AnalysisConfig(owner_id='a')
    a = calculate_slices(messages, config, author_id='a')
    b = calculate_slices(messages, config, author_id='b')
    assert a['d3'].value['median_seconds'] == 120
    assert b['d3'].value['median_seconds'] == 60
    assert a['d3'].denominator == 1 and b['d3'].denominator == 2

def test_direct_actor_counts_project_without_changing_chat_totals():
    messages = [Message(MessageKey(None, 'c', i), actor_id=actor, timestamp=datetime(2026, 1, i, tzinfo=timezone.utc), timestamp_precision='second', message_type='sticker') for i, actor in enumerate(['a', 'a', 'b'], 1)]
    config = AnalysisConfig(owner_id='a')
    assert calculate_slices(messages, config)['e11'].value['count'] == 3
    assert calculate_slices(messages, config, author_id='a')['e11'].value == 2
    assert calculate_slices(messages, config, author_id='b')['e11'].value == 1
