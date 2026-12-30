import importlib.util
from datetime import datetime, timezone
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('semantic_pilot', Path(__file__).resolve().parents[1] / 'scripts' / 'semantic_pilot.py')
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)
from telegram_wrapped.analytics.models import Message, MessageKey, AnalysisConfig


def msg(i, date, written='', spoken='', status=None):
    return Message(MessageKey(None, 'synthetic', i), timestamp=datetime.fromisoformat(date),
                   timestamp_precision='second', written_text=written, spoken_text=spoken, asr_status=status)

class PilotTest(unittest.TestCase):
    def test_period_sample_and_corpus_counts(self):
        messages = [msg(1, '2025-11-30T23:59:59+03:00', 'old'),
                    msg(2, '2025-12-01T00:00:00+03:00', 'one two'),
                    msg(3, '2026-04-01T00:00:00+03:00', 'three', 'four five', 'completed'),
                    msg(4, '2027-01-01T00:00:00+03:00', 'late')]
        result = pilot.inventory_chat(messages, AnalysisConfig(), lambda text: len(text.split()), sample_size=100,
                                      now=datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(result['messages'], 2)
        self.assertEqual(result['written_messages'], 2)
        self.assertEqual(result['spoken_messages'], 1)
        self.assertEqual(result['written_tokens']['estimate'], 3)
        self.assertEqual(result['spoken_tokens']['estimate'], 2)
        self.assertEqual(result['written_tokens']['sample_size'], 2)
        self.assertEqual(result['written_tokens']['standard_error'], 0)

    def test_sampling_is_reproducible_and_uncertainty_is_not_hidden(self):
        messages = [msg(i, '2026-01-01T00:00:00+03:00', 'x ' * i) for i in range(1, 21)]
        args = (messages, AnalysisConfig(), lambda text: len(text.split()))
        a = pilot.inventory_chat(*args, sample_size=5)
        self.assertEqual(a, pilot.inventory_chat(*args, sample_size=5))
        self.assertEqual(a['written_tokens']['sample_size'], 5)
        self.assertGreater(a['written_tokens']['standard_error'], 0)

if __name__ == '__main__': unittest.main()

class CalibrationTest(unittest.TestCase):
    def test_both_stages_and_failed_call_are_recorded(self):
        from unittest.mock import patch
        rows = [msg(1, '2026-01-01T00:00:00+03:00', 'hello')]
        profile = {'id': 'synthetic', 'context': 4096, 'max_tokens': 256}
        class FakeRuntime:
            def count(self, profile, text): return len(text.split())
            def __call__(self, profile, prompt, schema):
                if 'events' in prompt: raise RuntimeError('private data must not escape')
                return {'data': {'items': []}, 'input_tokens': 12, 'output_tokens': 3}
        def fake_prepare(messages, config, stage, profile, count):
            return [{'stage': stage, 'prompt': stage, 'schema': {}, 'messages': []}]
        with patch.object(pilot, 'prepare', fake_prepare), patch.object(pilot, 'validate', lambda u, d: d), \
             patch.object(pilot, 'aggregate', return_value={'i1': {'status': 'partial'}}):
            result = pilot.run_pilot(rows, AnalysisConfig(), {'themes': profile, 'events': profile}, FakeRuntime())
        self.assertEqual(result['stages']['themes']['calls'][0]['input_tokens'], 12)
        self.assertEqual(result['stages']['events']['calls'][0]['status'], 'failed')
        self.assertNotIn('private data', str(result))
        estimate = pilot.forecast({'eligible_messages': 10}, result)
        self.assertEqual(estimate['themes']['units'], 10)
        self.assertEqual(estimate['themes']['input_tokens'], 120)
        self.assertEqual(estimate['events']['status'], 'unavailable')

class FullInventoryTest(unittest.TestCase):
    def test_service_excluded_and_full_token_counts(self):
        from dataclasses import replace
        rows = [msg(1, '2026-01-01T00:00:00+03:00', 'one two'),
                replace(msg(2, '2026-01-01T00:00:00+03:00', 'service'), service=True)]
        result = pilot.inventory_chat(rows, AnalysisConfig(), lambda t: len(t.split()), sample_size=None)
        self.assertEqual(result['messages'], 1)
        self.assertEqual(result['written_tokens']['estimate'], 2)
        self.assertEqual(result['written_tokens']['method'], 'full')

    def test_retry_is_validated_and_sanitized(self):
        from unittest.mock import patch
        rows = [msg(1, '2026-01-01T00:00:00+03:00', 'hello')]
        profile = {'id': 'synthetic', 'context': 4096, 'max_tokens': 256}
        class Runtime:
            calls = 0
            def count(self, profile, text): return 1
            def __call__(self, profile, prompt, schema):
                self.calls += 1
                if self.calls == 1: raise ValueError('private')
                return {'data': {'items': []}, 'input_tokens': 5, 'output_tokens': 2}
        def fake_prepare(messages, config, stage, profile, count):
            return [{'stage': stage, 'prompt': stage, 'schema': {}, 'messages': []}]
        with patch.object(pilot, 'prepare', fake_prepare), patch.object(pilot, 'validate', lambda u, d: d), \
             patch.object(pilot, 'aggregate', return_value={}):
            result = pilot.run_pilot(rows, AnalysisConfig(), {'themes': profile, 'events': profile}, Runtime())
        self.assertEqual(result['stages']['themes']['calls'][0]['attempts'], 2)
        self.assertEqual(result['stages']['themes']['calls'][0]['error_codes'], ['INVALID_RESPONSE'])
        self.assertNotIn('private', str(result))

class ForecastTest(unittest.TestCase):
    def test_measured_units_and_retry_costs_drive_forecast(self):
        pilot_result = {'sample_eligible_messages': 10, 'aggregation_seconds': 2, 'stages': {
            'themes': {'sample_units': 2, 'attempted_units': 1, 'preparation_seconds': 1,
                       'calls': [{'status': 'completed', 'attempts': 2, 'input_tokens': 100,
                                  'output_tokens': 20, 'elapsed_seconds': 3}]}}}
        inventory = {'eligible_messages': 20, 'measured_stages': {'themes': {'units': 5, 'preparation_seconds': 7}}}
        result = pilot.forecast(inventory, pilot_result)['themes']
        self.assertEqual(result['units'], 5)
        self.assertEqual(result['estimated_attempts'], 10)
        self.assertEqual(result['input_tokens'], 500)
        self.assertEqual(result['seconds'], 24)

class ErrorCodeTest(unittest.TestCase):
    def test_only_allowlisted_validation_codes_are_exposed(self):
        self.assertEqual(pilot.error_code(ValueError('ungrounded_cancellation')), 'UNGROUNDED_CANCELLATION')
        self.assertEqual(pilot.error_code(ValueError('private identifier')), 'INVALID_RESPONSE')
        self.assertEqual(pilot.error_code(TimeoutError('private')), 'TIMEOUT')
