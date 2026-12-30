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
