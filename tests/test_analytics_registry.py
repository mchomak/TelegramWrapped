from datetime import datetime
import unittest
from zoneinfo import ZoneInfo

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.models import AnalysisConfig, Message, MessageKey
from telegram_wrapped.analytics.lexical import LexicalOptions
from telegram_wrapped.analytics.registry import METRIC_DEFINITIONS, compute_all, get_metric


class RegistryTests(unittest.TestCase):
    def test_registry_has_exact_catalog_partition_and_levels(self):
        self.assertEqual(len(METRIC_DEFINITIONS), 134)
        self.assertEqual(sum(item.level == 1 for item in METRIC_DEFINITIONS.values()), 67)
        self.assertEqual(sum(item.level == 2 for item in METRIC_DEFINITIONS.values()), 43)
        self.assertEqual(sum(item.level == 3 for item in METRIC_DEFINITIONS.values()), 12)
        self.assertEqual(sum(item.level == 4 for item in METRIC_DEFINITIONS.values()), 12)
        self.assertTrue(all(result.metric_id == metric_id for metric_id, result in compute_all(AnalysisContext.from_messages([])).items()))

    def test_removed_metrics_are_absent_from_catalog_and_results(self):
        removed = {"i5", "i6", "i17", "i18", "i19", "i20", "i21", "i22"}
        context = AnalysisContext.from_messages([])
        self.assertTrue(removed.isdisjoint(METRIC_DEFINITIONS))
        self.assertTrue(removed.isdisjoint(compute_all(context)))
        for metric_id in removed:
            with self.subTest(metric_id=metric_id), self.assertRaises(KeyError):
                get_metric(metric_id, context)

    def test_group_dispatch_is_repeatable_and_unimplemented_honest(self):
        time = datetime(2025, 12, 1, tzinfo=ZoneInfo("Europe/Moscow"))
        context = AnalysisContext.from_messages([Message(MessageKey(None, "chat", 1), actor_id="A", timestamp=time, timestamp_precision="second")], AnalysisConfig())
        first = compute_all(context)
        second = compute_all(context)
        self.assertEqual(first, second)
        self.assertEqual(first["a1"].value, 1)
        self.assertEqual(first["i1"].status.value, "deferred")
        self.assertEqual(first["j1"].status.value, "deferred")
        self.assertEqual(first["f1"].status.value, "partial")
        self.assertEqual(get_metric("a1", context), first["a1"])

    def test_unknown_id_is_rejected(self):
        context = AnalysisContext.from_messages([])
        with self.assertRaises(KeyError):
            get_metric("z999", context)

    def test_lexical_options_flow_through_compute_all_and_get_metric(self):
        time = datetime(2025, 12, 1, tzinfo=ZoneInfo("Europe/Moscow"))
        context = AnalysisContext.from_messages(
            [Message(MessageKey(None, "chat", 1), actor_id="A", timestamp=time, timestamp_precision="second", written_text="marker marker")],
            AnalysisConfig(),
        )
        defaults = compute_all(context)
        self.assertEqual(defaults["g1"].status.value, "unavailable")
        self.assertIsNone(defaults["g1"].value)

        options = LexicalOptions(profanity_terms=frozenset({"marker"}), stopwords=frozenset())
        configured = compute_all(context, lexical_options=options)
        self.assertEqual(configured["g1"].value["total_count"], 2)
        self.assertEqual(get_metric("g1", context, lexical_options=options), configured["g1"])


if __name__ == "__main__":
    unittest.main()
