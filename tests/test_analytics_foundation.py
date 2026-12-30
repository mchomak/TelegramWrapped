from datetime import datetime, timezone
import unittest
from zoneinfo import ZoneInfo

from telegram_wrapped.analytics import (
    AnalysisConfig,
    AnalysisContext,
    CoverageWindow,
    ForwardKind,
    Message,
    MessageKey,
    MetricResult,
    MetricStatus,
    Reaction,
)

_MISSING = object()


class AnalyticsFoundationTests(unittest.TestCase):
    def setUp(self):
        self.moscow = ZoneInfo("Europe/Moscow")
        self.key = MessageKey("account", "chat-1", 1)

    def message(self, *, key=None, timestamp=_MISSING, **changes):
        if timestamp is _MISSING:
            timestamp = datetime(2026, 2, 1, tzinfo=self.moscow)
        values = dict(
            key=key or self.key,
            actor_id="user-a",
            actor_name="A",
            chat_type="personal",
            timestamp=timestamp,
            timestamp_precision="unknown" if timestamp is None else "second",
            message_type="text",
            written_text="hello",
            source_refs=("synthetic:raw:1",),
        )
        values.update(changes)
        if values["timestamp"] is None:
            values["timestamp_precision"] = "unknown"
        return Message(**values)

    def test_message_key_keeps_same_message_id_separate_by_chat_and_account(self):
        self.assertNotEqual(self.key, MessageKey("account", "chat-2", 1))
        self.assertNotEqual(self.key, MessageKey("other-account", "chat-1", 1))

    def test_config_uses_moscow_half_open_default_period(self):
        config = AnalysisConfig()
        self.assertEqual(config.timezone, "Europe/Moscow")
        self.assertEqual(config.period_start, datetime(2025, 12, 1, tzinfo=self.moscow))
        self.assertEqual(config.period_end, datetime(2027, 1, 1, tzinfo=self.moscow))

    def test_config_rejects_naive_or_reversed_period(self):
        with self.assertRaises(ValueError):
            AnalysisConfig(period_start=datetime(2025, 12, 1))
        with self.assertRaises(ValueError):
            AnalysisConfig(
                period_start=datetime(2026, 1, 2, tzinfo=self.moscow),
                period_end=datetime(2026, 1, 1, tzinfo=self.moscow),
            )

    def test_context_keeps_start_and_excludes_exact_end(self):
        start = datetime(2025, 12, 1, tzinfo=self.moscow)
        end = datetime(2027, 1, 1, tzinfo=self.moscow)
        before_start = self.message(key=MessageKey("account", "chat-1", 0), timestamp=datetime(2025, 11, 30, 23, 59, 59, tzinfo=self.moscow))
        at_start = self.message(key=MessageKey("account", "chat-1", 2), timestamp=start)
        at_end = self.message(key=MessageKey("account", "chat-1", 3), timestamp=end)
        context = AnalysisContext.from_messages((before_start, at_start, at_end), AnalysisConfig())
        self.assertEqual(tuple(m.key for m in context.messages), (at_start.key,))

    def test_service_records_are_not_ordinary_messages(self):
        ordinary = self.message()
        service = self.message(key=MessageKey("account", "chat-1", 2), service=True)
        context = AnalysisContext.from_messages((ordinary, service), AnalysisConfig())
        self.assertEqual(tuple(m.key for m in context.messages), (ordinary.key,))
        self.assertEqual(context.excluded_service_count, 1)

    def test_missing_timestamp_is_retained_but_not_in_temporal_messages(self):
        undated = self.message(key=MessageKey("account", "chat-1", 2), timestamp=None)
        context = AnalysisContext.from_messages((undated,), AnalysisConfig())
        self.assertEqual(context.messages, (undated,))
        self.assertEqual(context.dated_messages, ())
        self.assertGreater(context.coverage.undated_messages, 0)

    def test_naive_message_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            self.message(timestamp=datetime(2026, 2, 1))

    def test_completed_asr_only_becomes_spoken_text_and_keeps_provenance(self):
        completed = self.message(
            written_text="",
            spoken_text="spoken words",
            asr_status="completed",
            asr_engine="local-engine",
            asr_model="local-model",
            asr_media_sha256="a" * 64,
            asr_result_job_id="job-1",
        )
        self.assertEqual(completed.lexical_text("spoken"), "spoken words")
        self.assertEqual(completed.asr_media_sha256, "a" * 64)
        with self.assertRaises(ValueError):
            self.message(spoken_text="must not be used", asr_status="failed")

    def test_forwarded_content_is_separate_and_only_verified_own_is_lexical(self):
        own = self.message(forward_kind=ForwardKind.OWN, origin_actor_id="user-a", forwarded_text="own forwarded body", written_text="my comment")
        other = self.message(key=MessageKey("account", "chat-1", 2), forward_kind=ForwardKind.OTHER, origin_actor_id="user-b", forwarded_text="foreign body", written_text="my comment")
        unknown = self.message(key=MessageKey("account", "chat-1", 3), forward_kind=ForwardKind.UNKNOWN, forwarded_text="unknown body", written_text="my comment")
        self.assertEqual(own.lexical_text("written"), "my comment own forwarded body")
        self.assertEqual(other.lexical_text("written"), "my comment")
        self.assertEqual(unknown.lexical_text("written"), "my comment")

    def test_foreign_or_unknown_forward_asr_is_excluded_from_author_lexicon(self):
        forwarded_other = self.message(
            forward_kind=ForwardKind.OTHER,
            origin_actor_id="user-b",
            forwarded_text="foreign written",
            written_text="my comment",
            spoken_text="foreign spoken",
            asr_status="completed",
        )
        self.assertEqual(forwarded_other.lexical_text("spoken"), "")
        self.assertEqual(forwarded_other.lexical_text("combined"), "my comment")

    def test_reaction_snapshot_and_recent_event_fields_are_distinct(self):
        reaction = Reaction(
            target_key=self.key,
            emoji="👍",
            snapshot_count=4,
            actor_id="user-b",
            occurred_at=datetime(2026, 2, 1, 0, 0, 5, tzinfo=timezone.utc),
            timestamp_precision="second",
        )
        self.assertEqual(reaction.snapshot_count, 4)
        self.assertEqual(reaction.actor_id, "user-b")
        self.assertEqual(reaction.timestamp_precision, "second")
        self.assertIsNone(Reaction(target_key=self.key, emoji="👍").occurred_at)

    def test_context_deduplicates_identical_source_copies_and_preserves_sources(self):
        first = self.message(source_refs=("raw:1",))
        same = self.message(source_refs=("enriched:1",))
        context = AnalysisContext.from_messages((first, same), AnalysisConfig())
        self.assertEqual(len(context.messages), 1)
        self.assertEqual(context.messages[0].source_refs, ("raw:1", "enriched:1"))
        self.assertEqual(context.conflicts, ())

    def test_context_quarantines_conflicting_duplicate_key_without_discarding_versions(self):
        first = self.message(source_refs=("raw:1",))
        other_version = self.message(source_refs=("enriched:1",), written_text="different")
        context = AnalysisContext.from_messages((first, other_version), AnalysisConfig())
        self.assertEqual(context.messages, ())
        self.assertEqual(len(context.conflicts), 1)
        self.assertEqual(context.conflicts[0].key, self.key)
        self.assertEqual(len(context.conflicts[0].versions), 2)

    def test_declared_chat_coverage_excludes_outside_coverage_events(self):
        start = datetime(2026, 1, 1, tzinfo=self.moscow)
        end = datetime(2026, 3, 1, tzinfo=self.moscow)
        config = AnalysisConfig(chat_coverage={"chat-1": CoverageWindow(start=start, end=end, source="synthetic", complete=True)})
        before = self.message(timestamp=datetime(2025, 12, 31, tzinfo=self.moscow))
        inside = self.message(key=MessageKey("account", "chat-1", 2), timestamp=datetime(2026, 2, 1, tzinfo=self.moscow))
        context = AnalysisContext.from_messages((before, inside), config)
        self.assertEqual(tuple(m.key for m in context.messages), (inside.key,))
        self.assertEqual(context.coverage.outside_declared_coverage, 1)

    def test_chat_coverage_can_distinguish_accounts_with_same_chat_id(self):
        coverage = {
            ("account-a", "same-id"): CoverageWindow(
                start=datetime(2026, 2, 1, tzinfo=self.moscow),
                end=datetime(2026, 3, 1, tzinfo=self.moscow),
                source="synthetic-account-a",
                complete=True,
            ),
            ("account-b", "same-id"): CoverageWindow(
                start=datetime(2026, 1, 1, tzinfo=self.moscow),
                end=datetime(2026, 2, 1, tzinfo=self.moscow),
                source="synthetic-account-b",
                complete=True,
            ),
        }
        config = AnalysisConfig(chat_coverage=coverage)
        a = self.message(
            key=MessageKey("account-a", "same-id", 1),
            timestamp=datetime(2026, 2, 5, tzinfo=self.moscow),
        )
        b = self.message(
            key=MessageKey("account-b", "same-id", 1),
            timestamp=datetime(2026, 2, 5, tzinfo=self.moscow),
        )
        context = AnalysisContext.from_messages((a, b), config)
        self.assertEqual(tuple(m.key for m in context.messages), (a.key,))
        self.assertEqual(context.coverage.outside_declared_coverage, 1)

    def test_coverage_completeness_is_separate_from_timestamp_fraction(self):
        start = datetime(2025, 12, 1, tzinfo=self.moscow)
        end = datetime(2027, 1, 1, tzinfo=self.moscow)
        message = self.message(timestamp=datetime(2026, 2, 1, tzinfo=self.moscow))
        incomplete = AnalysisContext.from_messages(
            (message,),
            AnalysisConfig(chat_coverage={"chat-1": CoverageWindow(start, end, "synthetic", False)}),
        )
        self.assertEqual(incomplete.coverage.dated_fraction, 1.0)
        self.assertFalse(incomplete.coverage.period_coverage_complete)
        self.assertEqual(len(incomplete.coverage.coverage_by_chat), 1)
        self.assertFalse(incomplete.coverage.coverage_by_chat[0].complete_period)

        complete = AnalysisContext.from_messages(
            (message,),
            AnalysisConfig(chat_coverage={"chat-1": CoverageWindow(start, end, "synthetic", True)}),
        )
        self.assertEqual(complete.coverage.dated_fraction, 1.0)
        self.assertTrue(complete.coverage.period_coverage_complete)
        self.assertTrue(complete.coverage.coverage_by_chat[0].complete_period)

    def test_metric_result_keeps_registry_fields(self):
        result = MetricResult(
            metric_id="a1",
            value=2,
            units="messages",
            status=MetricStatus.COMPUTED,
            method_version="2.0.0",
            evidence=(self.key,),
            coverage=1.0,
        )
        self.assertEqual(result.metric_id, "a1")
        self.assertEqual(result.value, 2)
        self.assertEqual(result.evidence, (self.key,))


if __name__ == "__main__":
    unittest.main()
