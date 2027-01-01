from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.models import AnalysisConfig
from telegram_wrapped.analytics.registry import compute_all
from telegram_wrapped.core.runner import run_analysis


def test_normal_run_equals_library():
    config = AnalysisConfig(owner_id='synthetic')
    assert run_analysis([], config) == compute_all(AnalysisContext.from_messages([], config))


def test_one_group_failure_is_isolated(monkeypatch):
    import telegram_wrapped.analytics.registry as registry
    def broken(context):
        raise RuntimeError('private text must not be exposed')
    groups = list(registry._GROUPS)
    groups[0] = broken
    monkeypatch.setattr(registry, '_GROUPS', tuple(groups))
    results = run_analysis([], AnalysisConfig(owner_id='synthetic'))
    assert len(results) == 134
    assert results['a1'].status == 'error'
    assert results['d1'].status != 'error'
    assert results['j1'].status == 'deferred'
    assert 'private text' not in str(results['a1'])

def test_missing_metric_is_error_not_unavailable(monkeypatch):
    import telegram_wrapped.analytics.registry as registry
    groups = list(registry._GROUPS)
    original = groups[0]
    def incomplete(context):
        data = original(context)
        del data['a1']
        return data
    groups[0] = incomplete
    monkeypatch.setattr(registry, '_GROUPS', tuple(groups))
    result = run_analysis([], AnalysisConfig(owner_id='synthetic'))
    assert result['a1'].status == 'error'
    assert result['a2'].status != 'error'


def test_foreign_metric_does_not_replace_other_group(monkeypatch):
    import telegram_wrapped.analytics.registry as registry
    groups = list(registry._GROUPS)
    original = groups[0]
    def invalid(context):
        data = original(context)
        data['d1'] = registry.compute_habits(context)['d1']
        return data
    groups[0] = invalid
    monkeypatch.setattr(registry, '_GROUPS', tuple(groups))
    result = run_analysis([], AnalysisConfig(owner_id='synthetic'))
    assert result['a1'].status != 'error'
    assert result['d1'].status != 'error'
