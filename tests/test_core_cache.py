from dataclasses import replace
from datetime import datetime
import unittest

from telegram_wrapped.analytics.lexical import LexicalOptions
from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow
from telegram_wrapped.core.cache import cache_fingerprint


class CacheFingerprintTests(unittest.TestCase):
    def setUp(self):
        self.args = dict(
            source_manifest={'sources': [{'role': 'raw', 'sha256': 'a' * 64}], 'decisions': {'mapping': 'explicit'}},
            account_id=None, chat_id='chat', config=AnalysisConfig(owner_id='owner'),
            lexical_options=LexicalOptions(person_aliases={'А': 'person'}),
            code_version='build-1', registry_version='registry-1',
            media_mode='verified', media_fingerprints={'opaque-media-1': 'b' * 64},
            media_inventory_complete=True,
        )

    def fingerprint(self, **changes):
        return cache_fingerprint(**(self.args | changes))

    def test_is_stable_and_mapping_order_does_not_change_key(self):
        options_a = replace(self.args['lexical_options'], person_aliases={'a': '1', 'b': '2'})
        options_b = replace(self.args['lexical_options'], person_aliases={'b': '2', 'a': '1'})
        self.assertEqual(self.fingerprint(lexical_options=options_a), self.fingerprint(lexical_options=options_b))
        self.assertEqual(len(self.fingerprint()), 64)

    def test_source_configuration_identity_and_media_invalidate(self):
        base = self.fingerprint()
        variants = [
            {'source_manifest': {'sources': [{'role': 'raw', 'sha256': 'c' * 64}], 'decisions': {'mapping': 'explicit'}}},
            {'source_manifest': {'sources': [{'role': 'raw', 'sha256': 'a' * 64}], 'decisions': {'mapping': 'different'}}},
            {'account_id': 'other'}, {'chat_id': 'other'}, {'code_version': 'build-2'},
            {'registry_version': 'registry-2'}, {'lexical_options': LexicalOptions(person_aliases={'А': 'other'})},
            {'config': replace(self.args['config'], owner_id='other')},
            {'config': replace(self.args['config'], mode='spoken')},
            {'config': replace(self.args['config'], timezone='UTC')},
            {'config': replace(self.args['config'], period_start=datetime.fromisoformat('2026-01-01T00:00:00+03:00'))},
            {'config': replace(self.args['config'], gap_seconds=5)},
            {'config': replace(self.args['config'], chat_coverage={'chat': CoverageWindow(complete=True)})},
            {'media_fingerprints': {'opaque-media-1': 'c' * 64}},
            {'media_mode': 'unhashed', 'media_fingerprints': {}},
        ]
        for variant in variants:
            with self.subTest(variant=variant):
                self.assertNotEqual(base, self.fingerprint(**variant))

    def test_refuses_missing_or_ambiguous_context(self):
        invalid = [
            {'source_manifest': {}}, {'source_manifest': {'sources': [], 'decisions': {}}},
            {'source_manifest': {'sources': [{'role': 'raw', 'sha256': 'bad'}], 'decisions': {}}},
            {'chat_id': ''}, {'config': AnalysisConfig()}, {'lexical_options': None},
            {'code_version': ''}, {'registry_version': ''}, {'media_mode': 'verified', 'media_fingerprints': None},
            {'media_inventory_complete': False}, {'media_fingerprints': {'x': 'broken'}},
            {'media_mode': 'unhashed', 'media_fingerprints': {'x': 'a' * 64}},
        ]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises((ValueError, TypeError)):
                self.fingerprint(**change)


if __name__ == '__main__':
    unittest.main()
