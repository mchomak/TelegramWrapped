import json
import pytest
from telegram_wrapped.core.dictionaries import load_lexical_options
from telegram_wrapped.core.runner import run_analysis
from telegram_wrapped.analytics.models import AnalysisConfig, Message, MessageKey


def test_valid_dictionary_is_applied(tmp_path):
    path = tmp_path / 'dict.json'
    path.write_text(json.dumps({'person_aliases': {'buddy': 'person-a'}, 'profanity_terms': ['fakeword']}), encoding='utf-8')
    options = load_lexical_options(path)
    assert options.person_aliases['buddy'] == 'person-a'
    assert options.profanity_terms == frozenset({'fakeword'})
    messages = [Message(MessageKey(None, 'synthetic', 1), actor_id='a', message_type='text', written_text='buddy')]
    assert run_analysis(messages, AnalysisConfig(owner_id='a'), lexical_options=options)['i9'].status != 'unavailable'
    assert run_analysis(messages, AnalysisConfig(owner_id='a'))['i9'].status == 'unavailable'


@pytest.mark.parametrize('data', [{'unknown': []}, {'person_aliases': {'x': 5}}, {'profanity_terms': 'not-a-list'}, {'person_aliases': {'': 'x'}}, {'min_count': 1}, []])
def test_invalid_config_rejected(tmp_path, data):
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    with pytest.raises(ValueError):
        load_lexical_options(path)


def test_example_template_loads_without_terms():
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / 'config' / 'dictionaries.example.json'
    options = load_lexical_options(path)
    assert options.person_aliases == {}
    assert options.place_aliases == {}
    assert not options.profanity_terms
