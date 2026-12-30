import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

from telegram_wrapped.analytics.registry import METRIC_DEFINITIONS
from telegram_wrapped.analytics.models import AnalysisConfig
from telegram_wrapped.core.runner import run_analysis
from telegram_wrapped.core.sources import load_messages
from telegram_wrapped.report_export import portable_result


def test_synthetic_example_matches_documented_contract():
    root = Path(__file__).resolve().parents[1] / 'docs' / 'core'
    schema = json.loads((root / 'result.schema.json').read_text(encoding='utf-8'))
    example = json.loads((root / 'result.example.json').read_text(encoding='utf-8'))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    validator.validate(example)
    assert schema['$schema'].endswith('/2020-12/schema')
    assert set(schema['required']) <= example.keys()
    assert set(example['metrics']) == set(METRIC_DEFINITIONS)
    statuses = schema['$defs']['metric']['properties']['status']['enum']
    for key, metric in example['metrics'].items():
        assert re.fullmatch(r'[a-j][0-9]+', key)
        assert metric['metric_id'] == key
        assert metric['status'] in statuses
        assert set(schema['$defs']['metric']['required']) <= metric.keys()
    invalid = json.loads(json.dumps(example))
    invalid['metrics']['a1']['status'] = 'bad-status'
    with pytest.raises(ValidationError):
        validator.validate(invalid)


def test_synthetic_portable_result_model_validates(tmp_path):
    root = Path(__file__).resolve().parents[1] / 'docs' / 'core'
    schema = json.loads((root / 'result.schema.json').read_text(encoding='utf-8'))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    source = tmp_path / 'fixture.json'
    source.write_text(json.dumps({'id': 42, 'type': 'personal_chat', 'messages': [
        {'id': 1, 'type': 'message', 'from_id': 'synthetic-owner',
         'date_unixtime': '1767225600', 'text': 'synthetic words'}
    ]}), encoding='utf-8')
    metrics = run_analysis(load_messages(source, '42'), AnalysisConfig(owner_id='synthetic-owner'))
    result = portable_result({'schema_version': '0.1', 'metrics': metrics})
    validator.validate(result)
    invalid = json.loads(json.dumps(result))
    del invalid['metrics']['a1']['status']
    with pytest.raises(ValidationError):
        validator.validate(invalid)
