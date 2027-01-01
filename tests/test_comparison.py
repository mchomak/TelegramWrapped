from telegram_wrapped.core.comparison import compute_comparison


def entry(run_id, chat_id, count, responses=25):
    return {'run': {'run_id': run_id, 'chat_id': chat_id, 'account_namespace': 'acct',
                    'owner_id': 'owner', 'participants': [{'id': 'owner'}, {'id': 'friend-' + chat_id}], 'timezone': 'UTC', 'period_start': '2026-01-01T00:00:00+00:00',
                    'period_end': '2027-01-01T00:00:00+00:00', 'mode': 'written',
                    'analysis_config': {'gap_seconds': 10800, 'long_gap_seconds': 86400},
                    'lexical_snapshot': {'sha256': 'dict'}, 'metrics': {'d3': {'status': 'computed', 'method_version': 'v1'}, 'f1': {'status': 'computed', 'method_version': 'v1'}, 'e1': {'status': 'computed', 'method_version': 'v1'}, 'a1': {'value': count, 'status': 'computed', 'method_version': 'v1', 'units': 'messages'}}},
            'features': {'schema_version': 1, 'chat_type': 'personal', 'coverage_complete': True,
                         'owner_responses': {'median_seconds': 10, 'observations': responses},
                         'distributions': {}}}


def test_ranks_ties_missing_distributions_and_deferred():
    result = compute_comparison([entry('a','1',10), entry('b','2',10), entry('c','3',5,2)])
    rows = result['metrics']['j1']['rows']
    assert [(r['run_id'], r['rank']) for r in rows] == [('a',1),('b',1),('c',3)]
    assert result['metrics']['f4']['status'] == 'unavailable'
    assert result['metrics']['j8']['status'] == 'deferred'
    assert next(r for r in result['metrics']['j7']['rows'] if r['run_id'] == 'c')['rank'] is None


def test_incompatible_coverage_and_duplicate_are_excluded():
    a, b, c, d = entry('a','1',10), entry('b','2',5), entry('c','3',4), entry('d','1',8)
    b['run']['timezone'] = 'Europe/Moscow'
    c['features']['coverage_complete'] = False
    snapshot = compute_comparison([a,b,c,d])
    assert snapshot['cohort_size'] == 1
    assert [x['reason'] for x in snapshot['exclusions']] == ['incompatible_config', 'incomplete_or_unknown_period_coverage', 'duplicate_chat_or_run']
    assert snapshot['status'] == 'unavailable'


def test_complete_distributions_leave_one_out_and_snapshot_is_frozen():
    entries = [entry('a','1',10), entry('b','2',9), entry('c','3',8)]
    for item, counts in zip(entries, [{'cat': 4, 'dog': 6}, {'cat': 1, 'dog': 9}, {'dog': 10}]):
        item['features']['distributions']['words'] = {'counts': counts, 'total': 10, 'complete': True, 'stopwords': []}
    rules = {'min_words': 1, 'min_count': 1}
    first = compute_comparison(entries, rules)
    a = next(row for row in first['metrics']['f4']['rows'] if row['run_id'] == 'a')
    cat = next(c for c in a['candidates'] if c['term'] == 'cat')
    assert (cat['count'], cat['denominator'], cat['other_count'], cat['other_denominator']) == (4, 10, 1, 20)
    assert cat['per_1000'] == 400
    assert cat['other_per_1000'] == 50
    entries[1]['features']['distributions']['words']['counts']['cat'] = 99
    assert cat['other_count'] == 1
    assert compute_comparison(entries, rules)['metrics']['f4']['status'] == 'unavailable'


def test_render_escapes_untrusted_text():
    from telegram_wrapped.core.comparison import comparison_html
    result = comparison_html({'name': '</pre><script>alert(1)</script>'})
    assert '<script>' not in result
    assert '&lt;script&gt;' in result


def test_features_use_owner_dedupe_and_full_snapshot():
    from datetime import datetime, timezone
    from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow, Message, MessageKey, Reaction
    from telegram_wrapped.analytics.lexical import LexicalOptions
    from telegram_wrapped.core.comparison import comparison_features
    start = datetime(2026,1,1,tzinfo=timezone.utc); end = datetime(2027,1,1,tzinfo=timezone.utc)
    config = AnalysisConfig(timezone='UTC', period_start=start, period_end=end, owner_id='owner', mode='written',
                            chat_coverage={'1': CoverageWindow(start, end, complete=True)})
    key = MessageKey('acct', '1', 1)
    m = Message(key, actor_id='owner', chat_type='personal', timestamp=start, timestamp_precision='second',
                written_text='cat cat dog', reactions=(Reaction(key, 'x', 4), Reaction(key, 'x', 4)))
    f = comparison_features([m,m], config, LexicalOptions(), {})
    assert f['coverage_complete'] is True
    assert f['distributions']['words']['counts'] == {'cat': 2, 'dog': 1}
    assert f['distributions']['reactions']['counts'] == {'x': 4}


def test_one_observation_never_receives_a_cohort_rank():
    a, b = entry('a','1',10), entry('b','2',None)
    rows = compute_comparison([a,b])['metrics']['j1']['rows']
    assert all(row['rank'] is None for row in rows)


def test_missing_metric_method_version_does_not_enter_rank():
    a, b = entry('a','1',10), entry('b','2',5)
    del b['run']['metrics']['a1']['method_version']
    rows = compute_comparison([a,b])['metrics']['j1']['rows']
    assert all(row['rank'] is None for row in rows)



def test_counterpart_identity_requires_ids_or_explicit_confirmation():
    a, b, c = entry('a','1',10), entry('b','2',9), entry('c','3',8)
    b['run']['participants'] = a['run']['participants']
    c['run']['participants'] = [{'name': 'friend'}]
    result = compute_comparison([a,b,c])
    assert [x['reason'] for x in result['exclusions']] == ['duplicate_counterpart', 'unconfirmed_counterpart']
    c['friend_key'] = 'manual-friend'; c['friend_key_confirmed'] = True
    result = compute_comparison([a,c])
    assert result['cohort_size'] == 2


def test_unfinished_asr_marks_spoken_distribution_incomplete():
    from datetime import datetime, timezone
    from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow, Message, MessageKey
    from telegram_wrapped.core.comparison import comparison_features
    start = datetime(2026,1,1,tzinfo=timezone.utc); end = datetime(2027,1,1,tzinfo=timezone.utc)
    cfg = AnalysisConfig(timezone='UTC', period_start=start, period_end=end, owner_id='owner', mode='combined', chat_coverage={'1': CoverageWindow(start,end,complete=True)})
    m = Message(MessageKey('acct','1',1), actor_id='owner', chat_type='personal', timestamp=start, timestamp_precision='second', message_type='voice_message')
    assert comparison_features([m], cfg, None, {})['distributions']['words']['complete'] is False


def test_reactions_compare_full_snapshot_and_new_cohort_leaves_old_unchanged():
    items = [entry('a','1',10), entry('b','2',9), entry('c','3',8)]
    for item, counts in zip(items, [{'x':4, 'y':2}, {'y':6}, {'y':6}]):
        item['features']['distributions']['reactions'] = {'counts': counts, 'total': 6, 'complete': True}
    before = compute_comparison(items, {'min_count': 1})
    row = next(r for r in before['metrics']['e15']['rows'] if r['run_id'] == 'a')
    x = next(c for c in row['candidates'] if c['term'] == 'x')
    assert (x['count'], x['other_count'], x['other_denominator'], x['unique_in_cohort']) == (4, 0, 12, True)
    fourth = entry('d','4',12)
    fourth['features']['distributions']['reactions'] = {'counts': {'x': 6}, 'total': 6, 'complete': True}
    after = compute_comparison(items + [fourth], {'min_count': 1})
    assert next(c for r in after['metrics']['e15']['rows'] if r['run_id'] == 'a' for c in r['candidates'] if c['term'] == 'x')['unique_in_cohort'] is False
    assert x['unique_in_cohort'] is True
    assert [r['rank'] for r in after['metrics']['j1']['rows']] == [1,2,3,4]


def test_comparison_uses_output_units_and_keeps_normalized_values():
    a, b = entry('a', '1', 100), entry('b', '2', 200)
    for item, count in ((a, 100), (b, 200)):
        item['run']['title'] = f'Synthetic chat {count}'
        source_metrics = {
            'c1': ({'seconds': count * 60, 'duration_unknown_messages': 0}, 'hours'),
            'b6': ({'night_count': count // 2, 'dated_count': count, 'fraction': 0.5}, 'messages'),
            'e2': ({'snapshot_total': count * 2}, 'reactions'),
            'e11': ({'count': 3}, 'stickers'),
        }
        for key, (value, units) in source_metrics.items():
            item['run']['metrics'][key] = {'value': value, 'units': units, 'method_version': 'v1', 'status': 'computed'}
        item['features']['gif_count'] = 2
    snapshot = compute_comparison([a, b])
    assert snapshot['cohort'][0]['title'] == 'Synthetic chat 100'
    audio = snapshot['metrics']['j2']['rows'][0]
    assert (audio['value'], audio['units']) == (12000, 'seconds')
    night = snapshot['metrics']['j4']['rows'][0]
    assert (night['value'], night['units'], night['fraction'], night['denominator']) == (100, 'messages', 0.5, 200)
    reactions = snapshot['metrics']['j5']['rows'][0]
    assert (reactions['per_1000_messages'], reactions['rate_denominator']) == (2000, 200)
    sends = snapshot['metrics']['j6']['rows'][0]
    assert (sends['value'], sends['units']) == (5, 'sends')


def test_id_and_confirmed_namespaced_key_are_one_counterpart():
    a, b = entry('a', '1', 5), entry('b', '2', 4)
    b['run']['participants'] = []
    b['friend_key'] = 'acct:friend-1'
    b['friend_key_confirmed'] = True
    snapshot = compute_comparison([a, b])
    assert snapshot['cohort_size'] == 1
    assert snapshot['exclusions'][0]['reason'] == 'duplicate_counterpart'


def test_unavailable_response_metric_keeps_compatible_chats_in_rank():
    a, b, c = entry('a', '1', 10), entry('b', '2', 8), entry('c', '3', 6)
    c['run']['metrics']['d3']['status'] = 'unavailable'
    rows = compute_comparison([a, b, c])['metrics']['j7']['rows']
    assert [(row['run_id'], row['rank']) for row in rows] == [('a', 1), ('b', 1), ('c', None)]


def test_observed_mode_preserves_coverage_and_still_requires_compatible_runs():
    a, b, c = entry('a', '1', 10), entry('b', '2', 8), entry('c', '3', 50)
    a['features']['coverage_complete'] = False
    b['features'].pop('coverage_complete')
    a['run']['effective_coverage'] = {'dated_messages': 9, 'undated_messages': 1}
    a['features']['observed_bounds'] = {
        'start': '2026-03-10T09:00:00+00:00', 'end': '2026-03-12T18:00:00+00:00',
        'precision': 'timestamp',
    }
    c['run']['mode'] = 'combined'

    assert compute_comparison([a, b])['cohort_size'] == 0
    snapshot = compute_comparison([a, b, c], observed=True)
    assert (snapshot['scope'], snapshot['status'], snapshot['cohort_size']) == ('observed', 'partial', 2)
    assert [item['coverage_complete'] for item in snapshot['cohort']] == [False, None]
    assert snapshot['cohort'][0]['coverage']['dated_messages'] == 9
    assert snapshot['cohort'][0]['observed_bounds'] == a['features']['observed_bounds']
    assert snapshot['exclusions'] == [{'run_id': 'c', 'reason': 'incompatible_config'}]
    assert 'incomplete_or_unknown_period_coverage' in snapshot['caveats']
    rows = snapshot['metrics']['j1']['rows']
    assert [(r['value'], r['rank'], r['status']) for r in rows] == [(10, 1, 'partial'), (8, 2, 'partial')]
    assert set(snapshot['metrics']) == {'e15', 'f4', *(f'j{i}' for i in range(1, 11))}
    assert snapshot['metrics']['j8']['status'] == 'unavailable'
    assert all(metric.get('reason') for metric in snapshot['metrics'].values() if not metric['rows'])


def test_observed_comparison_uses_measured_denominators_and_does_not_rank_missing_data():
    a, b, c = entry('a', '1', 10), entry('b', '2', 20), entry('c', '3', 9, 2)
    for item, values in zip((a, b, c), ((90, 2, 1, 4, 5, 3), (60, 1, 0, 3, 15, 8), (0, 0, 2, 0, 0, 0))):
        seconds, known, unknown, night, dated, reactions = values
        metrics = {
            'a10': dated,
            'c1': {'seconds': seconds, 'known_duration_messages': known, 'duration_unknown_messages': unknown},
            'b6': {'night_count': night, 'dated_count': dated},
            'e2': {'snapshot_total': None, 'snapshot_known_total': reactions, 'missing_snapshot_count_rows': 2},
            'e11': {'count': 2},
        }
        item['run']['metrics'].update({key: {'value': value, 'status': 'partial', 'method_version': 'v1'}
                                       for key, value in metrics.items()})
        item['features']['gif_count'] = 3
        item['features']['owner_responses']['median_seconds'] = seconds
        for kind in ('words', 'reactions'):
            item['features']['distributions'][kind] = {
                'counts': {'x': reactions} if reactions else {'y': 4},
                'total': reactions or 4, 'complete': False,
            }
    snapshot = compute_comparison([a, b, c], {'min_words': 1}, observed=True)
    metrics = snapshot['metrics']
    assert all(metrics[key]['status'] == 'partial' for key in metrics if key != 'j8')
    assert [(row['value'], row['denominator'], row['rank']) for row in metrics['j2']['rows']] == [
        (90, 2, 1), (60, 1, 2), (None, 0, None),
    ]
    assert metrics['j4']['rows'][0]['fraction'] == 0.8
    assert metrics['j5']['rows'][0]['per_1000_messages'] == 400
    assert metrics['j5']['rows'][0]['known_reactions_only'] is True
    assert metrics['j5']['rows'][-1]['rank'] is None
    assert metrics['j7']['rows'][0]['run_id'] == 'b'
    x = metrics['f4']['rows'][0]['candidates'][0]
    assert (x['term'], x['denominator'], x['other_denominator'], x['other_count']) == ('x', 3, 12, 8)
    assert x['not_observed_in_other_chats'] is False
    assert all(record['run_id'] != 'c' or not any(item['metric_id'] == 'j2' for item in record['candidates'])
               for record in metrics['j10']['rows'])


def test_observed_topics_require_compatible_validated_revisions():
    a, b = entry('a', '1', 10), entry('b', '2', 20)
    for item, topic in ((a, 'work'), (b, 'travel')):
        key = {'account_id': 'acct', 'chat_id': item['run']['chat_id'], 'message_id': 1}
        item['semantic_metrics'] = {'i1': {'status': 'partial', 'coverage': 0.5, 'method_version': 'v1', 'details': {
            'taxonomy_version': 'semantic-topics-1', 'model_key': 'model', 'topic_distribution': {topic: 1},
            'items': [{'topic': topic, 'evidence': [key]}],
        }}}

    assert compute_comparison([a, b])['metrics']['j8']['status'] == 'unavailable'
    j8 = compute_comparison([a, b], observed=True)['metrics']['j8']
    assert j8['status'] == 'partial'
    assert j8['reason'] == 'model_extraction_candidates_not_proof_of_absence'
    assert j8['rows'][0]['coverage'] == 0.5
    assert j8['rows'][0]['candidates'] == [{
        'topic': 'work', 'message_count': 1, 'not_observed_in_other_chats': True,
        'evidence': [{'account_id': 'acct', 'chat_id': '1', 'message_id': 1}],
    }]
    a['semantic_metrics']['i1']['details']['items'][0]['evidence'][0]['account_id'] = 'unrelated'
    assert compute_comparison([a, b], observed=True)['metrics']['j8']['status'] == 'unavailable'
    assert j8['rows'][0]['candidates'][0]['evidence'][0]['account_id'] == 'acct'


def test_observed_comparison_clears_derived_values_when_methods_conflict():
    a, b = entry('a', '1', 10), entry('b', '2', 20)
    for item, version in ((a, 'v1'), (b, 'v2')):
        for key, value in (
            ('b6', {'night_count': 3, 'dated_count': 10, 'fraction': 0.3}),
            ('e2', {'snapshot_total': 5}),
        ):
            item['run']['metrics'][key] = {'value': value, 'status': 'computed', 'method_version': version}
    metrics = compute_comparison([a, b], observed=True)['metrics']
    for key, derived in (('j4', 'fraction'), ('j5', 'per_1000_messages')):
        assert metrics[key]['status'] == 'unavailable'
        for row in metrics[key]['rows']:
            assert row['reason'] == 'incompatible_metric_version'
            assert row['value'] is row['rank'] is row[derived] is None
