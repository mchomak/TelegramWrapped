from datetime import datetime, timedelta
import unittest
from zoneinfo import ZoneInfo

from telegram_wrapped.analytics.models import (
    AnalysisConfig,
    CoverageWindow,
    Message,
    MessageKey,
    MetricStatus,
)
from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.quantitative import compute_quantitative
from telegram_wrapped.analytics.quantitative import _rolling_peak, _voice_runs


MOSCOW = ZoneInfo("Europe/Moscow")


def at(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=MOSCOW)


def message(
    ident: int,
    actor: str | None,
    when: str | None,
    *,
    kind: str = "text",
    written: str = "",
    spoken: str = "",
    asr: str | None = None,
    duration: float | None = None,
    size: int | None = None,
    chat: str = "pair",
    chat_type: str = "private",
) -> Message:
    return Message(
        key=MessageKey(None, chat, ident),
        actor_id=actor,
        chat_type=chat_type,
        timestamp=at(when) if when else None,
        timestamp_precision="second" if when else "missing",
        message_type=kind,
        written_text=written,
        spoken_text=spoken,
        asr_status=asr,
        duration_seconds=duration,
        media_size_bytes=size,
    )


class QuantitativeMetricsTests(unittest.TestCase):
    def test_a_metrics_keep_unknown_and_deduplicate_by_identity(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T00:00:00", written="hey 123"),
                message(2, "B", "2025-12-01T00:00:01", written="yo"),
                message(3, None, None, written="unknown"),
                message(4, "A", "2025-12-01T00:00:02", kind="voice_message", spoken="hello there", asr="completed"),
            ],
            AnalysisConfig(),
        )
        result = compute_quantitative(context)
        self.assertEqual(result["a1"].value, 4)
        self.assertEqual(result["a2"].value["counts"]["A"], 2)
        self.assertEqual(result["a2"].value["counts"]["B"], 1)
        self.assertEqual(result["a2"].value["unknown"], 1)
        self.assertEqual(result["a2"].value["by_actor"], {"A": 50.0, "B": 25.0, "unknown": 25.0})
        self.assertEqual(result["a3"].value, 5)
        self.assertEqual(result["a4"].value["including_spaces"], 16)
        self.assertEqual(result["a4"].value["excluding_whitespace"], 15)
        self.assertEqual(result["a5"].value["total_pages"], 5 / 250)
        self.assertEqual(result["a5"].value["written_pages"], 3 / 250)
        self.assertEqual(result["a5"].value["spoken_pages"], 2 / 250)
        self.assertEqual(result["a6"].value["observed_days"], 1)
        self.assertEqual(result["a6"].value["messages_per_covered_day"], 3.0)
        self.assertEqual(result["a6"].value["messages_per_active_day"], 3.0)
        self.assertEqual(result["a6"].value["by_actor"]["A"]["messages_per_active_day"], 2.0)
        self.assertEqual(result["a6"].value["by_actor"]["unknown"]["messages_per_active_day"], 0.0)
        self.assertEqual(result["a7"].value["by_type"]["voice_message"], 1)
        self.assertEqual(result["a7"].value["by_actor"]["B"], {"text": 1})
        self.assertEqual(result["a8"].value["written_words"], 3)
        self.assertEqual(result["a8"].value["spoken_words"], 2)
        self.assertEqual(result["a8"].value["written_fraction"], 3 / 5)
        self.assertEqual(result["a8"].value["spoken_fraction"], 2 / 5)
        self.assertEqual(result["a8"].value["by_actor"]["A"], {"written_words": 1, "spoken_words": 2})
        self.assertEqual(result["a9"].value["leaders"], ["A"])
        self.assertEqual(result["a9"].value["words"], 3)
        self.assertEqual(result["a9"].value["by_actor"], {"A": 3, "B": 1})
        self.assertEqual(result["a9"].value["unknown_author_words"], 1)
        self.assertEqual(result["a10"].value, 1)
        self.assertEqual(result["a10"].details["period_days"], 396)
        self.assertEqual(result["a10"].details["active_fraction"], 1 / 396)
        self.assertEqual(result["a1"].status, MetricStatus.PARTIAL)

    def test_b_metrics_apply_local_time_and_preserve_ties(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T00:00:00"),
                message(2, "B", "2025-12-01T06:00:00"),
                message(3, "A", "2025-12-02T00:00:00"),
                message(4, "B", "2025-12-02T06:00:00"),
            ],
            AnalysisConfig(chat_coverage={"pair": CoverageWindow(at("2025-12-01T00:00:00"), at("2025-12-04T00:00:00"), complete=True)}),
        )
        result = compute_quantitative(context)
        self.assertEqual(result["b1"].value["leaders"], [0, 6])
        self.assertEqual(result["b1"].value["by_hour"][0], 2)
        self.assertEqual(result["b1"].value["by_hour"][6], 2)
        self.assertEqual(result["b2"].value["dates"], ["2025-12-01", "2025-12-02"])
        self.assertEqual(result["b2"].value["count"], 2)
        self.assertEqual(result["b4"].value["leaders"], [0, 1])
        self.assertEqual(result["b4"].value["average_per_covered_day"], {0: 2.0, 1: 2.0, 2: 0.0, 3: None, 4: None, 5: None, 6: None})
        self.assertEqual(result["b6"].value["night_count"], 2)
        self.assertEqual(result["b6"].value["fraction"], 0.5)
        self.assertEqual(result["b9"].value["morning_count"], 2)
        self.assertEqual(result["b9"].value["fraction"], 0.5)
        self.assertEqual(result["b10"].value["weekdays"]["count"], 4)
        self.assertEqual(result["b10"].value["weekdays"]["average"], 4 / 3)
        self.assertEqual(result["b10"].value["weekend"]["count"], 0)
        self.assertIsNone(result["b10"].value["weekend"]["average"])
        self.assertEqual(result["b12"].value["calendar"]["2025-12-03"], 0)
        self.assertEqual(result["b12"].value["zero_days_included"], True)
        self.assertEqual(result["b14"].value["count"], 1)
        self.assertEqual(result["b14"].value["peak_windows"][0], {
            "start_at": "2025-12-01T00:00:00+03:00", "end_at": "2025-12-01T01:00:00+03:00",
        })
        self.assertEqual(len(result["b14"].evidence), 4)

    def test_b3_b5_b11_b13_have_exact_calendar_aggregates(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2026-01-01T10:00:00"),
                message(2, "A", "2026-01-01T10:01:00"),
                message(3, "B", "2026-01-03T10:00:00"),
                message(4, "B", "2026-01-05T10:00:00"),
                message(5, "A", "2026-01-07T10:00:00"),
                message(6, "A", "2026-03-01T10:00:00"),
                message(7, "B", "2026-06-01T10:00:00"),
                message(8, "B", "2026-06-02T10:00:00"),
                message(9, "A", "2026-09-01T10:00:00"),
            ],
            AnalysisConfig(
                chat_coverage={
                    "pair": CoverageWindow(
                        at("2025-12-01T00:00:00"),
                        at("2027-01-01T00:00:00"),
                        "synthetic-full-period",
                        True,
                    )
                }
            ),
        )
        result = compute_quantitative(context)

        self.assertEqual(result["b3"].value["leaders"], ["2026-01"])
        self.assertEqual(result["b3"].value["max_count"], 5)
        self.assertEqual(
            result["b3"].value["by_month"],
            {"2026-01": 5, "2026-03": 1, "2026-06": 2, "2026-09": 1},
        )
        self.assertTrue(result["b3"].value["complete_coverage"])

        self.assertEqual(
            result["b5"].value["counts"],
            {"winter": 5, "spring": 1, "summer": 2, "autumn": 1},
        )
        self.assertEqual(result["b5"].value["leaders"], ["winter"])
        self.assertEqual(
            result["b5"].value["covered_days"],
            {"winter": 121, "spring": 92, "summer": 92, "autumn": 91},
        )

        self.assertEqual(result["b11"].value["count"], 5)
        self.assertEqual(result["b11"].value["leaders"], ["2026-01-01"])
        self.assertEqual(result["b11"].value["by_window"]["2026-01-01"], 5)

        self.assertEqual(
            result["b13"].value["by_actor_month"],
            {
                "A": {"2026-01": 3, "2026-03": 1, "2026-09": 1},
                "B": {"2026-01": 2, "2026-06": 2},
            },
        )
        self.assertEqual(len(result["b13"].value["covered_months"]), 13)
        self.assertEqual(result["b13"].value["covered_months"][0], "2025-12")
        self.assertEqual(result["b13"].value["covered_months"][-1], "2026-12")
        self.assertFalse(result["b13"].value["incomplete_coverage"])

    def test_b7_reports_night_counts_and_both_shares_per_actor(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T01:00:00"),
                message(2, "A", "2025-12-01T05:59:00"),
                message(3, "A", "2025-12-01T12:00:00"),
                message(4, "B", "2025-12-02T02:00:00"),
                message(5, "B", "2025-12-02T06:00:00"),
            ],
            AnalysisConfig(
                chat_coverage={
                    "pair": CoverageWindow(
                        at("2025-12-01T00:00:00"),
                        at("2027-01-01T00:00:00"),
                        "synthetic-full-period",
                        True,
                    )
                }
            ),
        )
        result = compute_quantitative(context)["b7"]

        self.assertEqual(
            result.value["by_actor"],
            {
                "A": {
                    "night_count": 2,
                    "share_of_night": 2 / 3,
                    "share_of_actor_messages": 2 / 3,
                },
                "B": {
                    "night_count": 1,
                    "share_of_night": 1 / 3,
                    "share_of_actor_messages": 1 / 2,
                },
            },
        )
        self.assertEqual(result.denominator, 3)
        self.assertEqual(result.status, MetricStatus.COMPUTED)

    def test_c2_aggregates_known_voice_and_audio_duration_by_message_sender(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T10:00:00", kind="voice_message", duration=10),
                message(2, "A", "2025-12-01T10:01:00", kind="audio", duration=20),
                message(3, "B", "2025-12-01T10:02:00", kind="voice_message", duration=30),
                message(4, "B", "2025-12-01T10:03:00", kind="audio", duration=5),
                message(5, "B", "2025-12-01T10:04:00", kind="video_message", duration=90),
            ],
            AnalysisConfig(
                chat_coverage={
                    "pair": CoverageWindow(
                        at("2025-12-01T00:00:00"),
                        at("2027-01-01T00:00:00"),
                        "synthetic-full-period",
                        True,
                    )
                }
            ),
        )
        result = compute_quantitative(context)["c2"]

        self.assertEqual(result.value["by_actor_seconds"], {"A": 30, "B": 35})
        self.assertEqual(result.value["leaders"], ["B"])
        self.assertEqual(result.value["speaker_identity"], "message sender; actual recorded speaker is not known")
        self.assertEqual(result.units, "seconds")
        self.assertEqual(result.status, MetricStatus.COMPUTED)

    def test_c_metrics_separate_voice_audio_round_video_and_asr(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T10:00:00", kind="voice_message", spoken="один два", asr="completed", duration=10),
                message(2, "A", "2025-12-01T10:00:20", kind="audio", spoken="три четыре пять", asr="completed", duration=20),
                message(3, "B", "2025-12-01T10:00:40", kind="video_message", duration=30),
                message(4, "B", "2025-12-01T10:01:00", kind="video_message", duration=None),
                message(5, "A", "2025-12-01T10:01:20", kind="voice_message", duration=None),
            ],
            AnalysisConfig(),
        )
        result = compute_quantitative(context)
        self.assertAlmostEqual(result["c1"].value["hours"], 30 / 3600)
        self.assertEqual(result["c1"].value["seconds"], 30)
        self.assertEqual(result["c1"].value["duration_unknown_messages"], 1)
        self.assertEqual(result["c1"].value["round_video_seconds"], 30)
        self.assertEqual(result["c3"].value["voice_message"], 2)
        self.assertEqual(result["c3"].value["audio"], 1)
        self.assertEqual(result["c3"].value["by_actor"]["A"], {"voice_message": 2, "audio": 1})
        self.assertEqual(result["c4"].value["duration_seconds"], 10)
        self.assertEqual(result["c4"].value["messages"], [{"key": MessageKey(None, "pair", 1), "actor_id": "A", "timestamp": "2025-12-01T10:00:00+03:00", "media_path": None}])
        self.assertEqual(result["c5"].value["mean_seconds"], 10)
        self.assertEqual(result["c5"].value["known_duration_count"], 1)
        self.assertEqual(result["c5"].value["by_actor"]["A"], {"seconds": 10, "known_duration_count": 1, "mean_seconds": 10.0})
        self.assertEqual(result["c6"].value["spoken_words"], 5)
        self.assertEqual(result["c6"].value["asr_coverage_fraction"], 2 / 5)
        self.assertEqual(result["c6"].value["known_duration_seconds"], 30)
        self.assertEqual(result["c7"].value["words_per_minute"], 10)
        self.assertEqual(result["c7"].value["duration_seconds"], 30)
        self.assertEqual(result["c7"].value["eligible_files"], 2)
        self.assertEqual(result["c8"].value["date"], "2025-12-01")
        self.assertEqual(result["c8"].value["duration_seconds"], 30)
        self.assertEqual(result["c10"].value["count"], 2)
        self.assertEqual(result["c10"].value["by_actor"], {"B": 2})
        self.assertEqual(result["c11"].value["duration_seconds"], 30)
        self.assertEqual(result["c11"].value["known_duration_count"], 1)
        self.assertEqual(result["c11"].value["unknown_duration_count"], 1)
        self.assertEqual(result["c16"].value["by_actor"]["A"]["voice_fraction"], 2 / 3)
        self.assertEqual(result["c16"].value["by_actor"]["A"]["audio_fraction"], 1 / 3)
        self.assertEqual(result["c16"].value["by_actor"]["A"]["message_count"], 3)
        self.assertEqual(result["c16"].value["by_actor"]["B"]["video_message_fraction"], 1)
        self.assertEqual(result["c17"].value["max_run"], 1)
        self.assertEqual(result["c6"].status, MetricStatus.PARTIAL)

    def test_period_end_is_exclusive_and_evidence_keys_are_stable(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2026-12-31T23:59:59"),
                message(2, "B", "2027-01-01T00:00:00"),
            ],
            AnalysisConfig(),
        )
        result = compute_quantitative(context)
        self.assertEqual(result["a1"].value, 1)
        self.assertEqual(result["a1"].details["by_type"], {"text": 1})

    def test_a1_status_uses_declared_period_coverage_not_timestamp_fraction(self):
        start = at("2025-12-01T00:00:00")
        end = at("2027-01-01T00:00:00")
        row = message(1, "A", "2026-02-01T10:00:00")
        incomplete = AnalysisContext.from_messages(
            [row], AnalysisConfig(chat_coverage={"pair": CoverageWindow(start, end, "synthetic", False)})
        )
        result = compute_quantitative(incomplete)["a1"]
        self.assertEqual(result.value, 1)
        self.assertEqual(result.coverage, 1.0)
        self.assertEqual(result.status, MetricStatus.PARTIAL)
        self.assertTrue(any("coverage" in warning.lower() for warning in result.warnings))

        complete = AnalysisContext.from_messages(
            [row], AnalysisConfig(chat_coverage={"pair": CoverageWindow(start, end, "synthetic", True)})
        )
        result = compute_quantitative(complete)["a1"]
        self.assertEqual(result.status, MetricStatus.COMPUTED)
        self.assertFalse(any("coverage" in warning.lower() for warning in result.warnings))

    def test_b8_uses_latest_local_clock_time_not_latest_calendar_timestamp(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T05:59:00"),
                message(2, "B", "2025-12-31T04:30:00"),
                message(3, "B", "2025-12-31T05:59:00"),
            ],
            AnalysisConfig(),
        )
        result = compute_quantitative(context)
        self.assertEqual(result["b8"].value["local_time"], "05:59:00")
        self.assertEqual(result["b8"].value["dates"], ["2025-12-01", "2025-12-31"])
        self.assertEqual(result["b8"].value["message_ids"], [MessageKey(None, "pair", 1), MessageKey(None, "pair", 3)])

    def test_rolling_peak_handles_dense_ties_without_duplicate_evidence(self):
        data = tuple(message(i, "A", (datetime(2025, 12, 1, 10, 0, tzinfo=MOSCOW) + timedelta(seconds=i)).isoformat()) for i in range(2000))
        peak, evidence, starts = _rolling_peak(data, MOSCOW, 3600)
        self.assertEqual(peak, len(data))
        self.assertEqual(starts, (data[0].timestamp,))
        self.assertEqual(len(evidence), len(data))
        self.assertEqual(len({item.key for item in evidence}), len(data))

    def test_undated_message_conservatively_breaks_voice_run(self):
        context = AnalysisContext.from_messages(
            [
                message(1, "A", "2025-12-01T10:00:00", kind="voice_message"),
                message(2, "A", None, kind="text"),
                message(3, "A", "2025-12-01T10:00:20", kind="voice_message"),
            ],
            AnalysisConfig(),
        )
        self.assertEqual(_voice_runs(context).value["max_run"], 1)

    def test_a9_unknown_author_words_never_make_unknown_a_participant_leader(self):
        context = AnalysisContext.from_messages(
            [message(1, None, "2025-12-01T10:00:00", written="unknown words dominate"), message(2, "A", "2025-12-01T10:01:00", written="one")]
        )
        result = compute_quantitative(context)["a9"]
        self.assertEqual(result.value["leaders"], ["A"])
        self.assertEqual(result.value["unknown_author_words"], 3)
        self.assertEqual(result.status, MetricStatus.PARTIAL)


if __name__ == "__main__":
    unittest.main()
