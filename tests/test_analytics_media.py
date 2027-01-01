from datetime import datetime, timedelta
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo
from unittest.mock import patch

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.models import (
    AnalysisConfig,
    CoverageWindow,
    ForwardKind,
    Message,
    MessageKey,
    Reaction,
)
from telegram_wrapped.analytics.media_reactions import compute_media_reactions


ZONE = ZoneInfo("Europe/Moscow")


def dt(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=ZONE)


def make_message(ident, actor, time, **kwargs):
    key = MessageKey(None, "chat", ident)
    return Message(
        key=key,
        actor_id=actor,
        timestamp=dt(time) if time else None,
        timestamp_precision="second" if time else "missing",
        message_type=kwargs.pop("message_type", "text"),
        written_text=kwargs.pop("written_text", ""),
        reactions=tuple(kwargs.pop("reactions", ())),
        **kwargs,
    )


class MediaReactionMetricsTests(unittest.TestCase):
    def test_snapshot_reactions_do_not_double_count_recent_details(self):
        first = MessageKey(None, "chat", 1)
        second = MessageKey(None, "chat", 2)
        data = [
            make_message(
                1,
                "A",
                "2025-12-01T10:00:00",
                written_text="great 👍🏽 👨‍👩‍👧‍👦 👍🏽",
                reactions=(
                    Reaction(first, "❤️", snapshot_count=3, actor_id="B", occurred_at=dt("2025-12-01T10:00:02"), timestamp_precision="second", reaction_id="r1"),
                    Reaction(first, "❤️", snapshot_count=None, actor_id="C", occurred_at=dt("2025-12-01T10:00:03"), timestamp_precision="second", reaction_id="r2"),
                    Reaction(first, "👍", snapshot_count=2),
                ),
            ),
            make_message(2, "B", "2025-12-01T10:01:00", reactions=(Reaction(second, "❤️", snapshot_count=1),)),
        ]
        result = compute_media_reactions(AnalysisContext.from_messages(data))
        self.assertEqual(result["e1"].value["top"][0]["key"], "❤️")
        self.assertEqual(
            result["e1"].value["top"],
            [
                {"key": "❤️", "count": 4, "custom": False},
                {"key": "👍", "count": 2, "custom": False},
            ],
        )
        self.assertTrue(result["e1"].value["snapshot"])
        self.assertEqual(result["e1"].value["by_actor"], {
            actor: [{"key": "❤️", "count": 1, "custom": False}] for actor in ("B", "C")
        })
        self.assertEqual(result["e6"].value["by_actor"]["A"][0], {"emoji": "👍🏽", "count": 2})
        self.assertEqual(result["e2"].value["snapshot_total"], 6)
        self.assertEqual(result["e2"].value["snapshot_known_total"], 6)
        self.assertEqual(result["e2"].value["confirmed_recent_events"], 2)
        self.assertEqual(result["e2"].value["unattributed_snapshot_count"], 4)
        self.assertEqual(result["e2"].status.value, "partial")
        self.assertEqual(result["e5"].value["by_actor"], {"B": 1, "C": 1})
        self.assertEqual(result["e3"].value["by_actor"]["B"], "❤️")
        self.assertEqual(result["e3"].value["counts_by_actor"], {"B": {"❤️": 1}, "C": {"❤️": 1}})
        self.assertEqual(result["e5"].value["unknown_actor_count"], 4)
        self.assertEqual(result["e7"].value["total"], 3)
        self.assertEqual(result["e7"].value["by_actor"], {"A": 3, "B": 0})
        self.assertEqual(result["e8"].value["unique_count"], 2)
        self.assertEqual(result["e8"].value["unique"], ["👍🏽", "👨‍👩‍👧‍👦"])
        self.assertEqual(result["e9"].value["max_count"], 3)
        self.assertEqual(result["e9"].value["message_keys"], [first])
        self.assertEqual(result["e9"].evidence, (first,))
        self.assertEqual(result["e9"].value["winners"], [
            {"message_id": 1, "actor_id": "A", "timestamp": "2025-12-01T10:00:00+03:00"}
        ])
        self.assertEqual(result["e14"].value["seconds"], 2)

    def test_media_sizes_types_urls_forwards_and_first_message(self):
        data = [
            make_message(
                10,
                "A",
                "2025-12-01T00:00:00",
                message_type="photo",
                media_size_bytes=100,
                media_path="missing/photo.jpg",
                written_text="See https://WWW.Example.com/a and example.com",
            ),
            make_message(11, "B", "2025-12-02T00:00:00", message_type="video", media_size_bytes=None),
            make_message(12, "B", "2025-12-03T00:00:00", message_type="video_message", media_size_bytes=50),
            make_message(13, "B", "2025-12-04T00:00:00", message_type="document", media_size_bytes=25, media_mime_type="application/pdf", media_path="missing/report.pdf"),
        ]
        result = compute_media_reactions(AnalysisContext.from_messages(data))
        self.assertEqual(result["h1"].value["count"], 1)
        self.assertEqual(result["h1"].value["by_actor"], {"A": 1, "B": 0})
        self.assertEqual(result["h2"].value["count"], 1)
        self.assertEqual(result["h2"].value["by_type"], {"video": 1, "video_file": 0})
        self.assertEqual(result["h3"].value["known_bytes"], 175)
        self.assertEqual(result["h3"].value["decimal_gigabytes"], 175 / 1_000_000_000)
        self.assertEqual(result["h3"].value["known_size_messages"], 3)
        self.assertEqual(result["h3"].value["unknown_size_messages"], 1)
        self.assertEqual(result["h4"].value["forward_count"], 0)
        self.assertEqual(result["h5"].value["total_occurrences"], 2)
        self.assertEqual(
            result["h5"].value["occurrences"],
            [
                {"message_key": MessageKey(None, "chat", 10), "host": "example.com", "url": "https://WWW.Example.com/a"},
                {"message_key": MessageKey(None, "chat", 10), "host": "example.com", "url": "example.com"},
            ],
        )
        self.assertEqual(result["h6"].value["top"][0]["host"], "example.com")
        self.assertEqual(result["h6"].value["top"][0]["count"], 2)
        self.assertEqual(result["h11"].value["count"], 1)
        self.assertEqual(result["h11"].value["by_mime_or_extension"], {"application/pdf": 1})
        self.assertEqual(result["h13"].value["date"], "2025-12-01")
        self.assertEqual(result["h13"].value["dates"], ["2025-12-01", "2025-12-02", "2025-12-03", "2025-12-04"])
        self.assertEqual(result["h13"].value["count"], 1)
        self.assertEqual(result["h13"].value["by_type"]["2025-12-03"], {"video_message": 1})
        self.assertEqual(result["i23"].value["message_keys"], [MessageKey(None, "chat", 10)])
        self.assertEqual(result["i23"].value["timestamp"], "2025-12-01T00:00:00+03:00")
        self.assertEqual(result["i23"].value["authors"], ["A"])
        self.assertEqual(result["i23"].evidence, (MessageKey(None, "chat", 10),))

    def test_h4_counts_own_other_and_unknown_forward_kinds_once_each(self):
        result = compute_media_reactions(
            AnalysisContext.from_messages(
                [
                    make_message(1, "A", "2025-12-01T10:00:00", forward_kind=ForwardKind.OWN, origin_actor_id="A"),
                    make_message(2, "B", "2025-12-01T10:01:00", forward_kind=ForwardKind.OTHER, origin_actor_id="C"),
                    make_message(3, None, "2025-12-01T10:02:00", forward_kind=ForwardKind.UNKNOWN),
                    make_message(4, "A", "2025-12-01T10:03:00"),
                ]
            )
        )["h4"]

        self.assertEqual(result.value["forward_count"], 3)
        self.assertEqual(result.value["by_actor"], {"A": 1, "B": 1, "unknown": 1})
        self.assertEqual(result.value["by_origin_kind"], {"other": 1, "own": 1, "unknown": 1})
        self.assertEqual(
            result.evidence,
            (MessageKey(None, "chat", 1), MessageKey(None, "chat", 2), MessageKey(None, "chat", 3)),
        )

    def test_h1_and_i23_status_reflect_declared_period_coverage(self):
        row = make_message(1, "A", "2026-02-01T10:00:00", message_type="photo")
        start, end = dt("2025-12-01T00:00:00"), dt("2027-01-01T00:00:00")
        incomplete = AnalysisContext.from_messages(
            [row], AnalysisConfig(chat_coverage={"chat": CoverageWindow(start, end, "synthetic", False)})
        )
        partial = compute_media_reactions(incomplete)
        for metric_id in ("h1", "i23"):
            self.assertEqual(partial[metric_id].status.value, "partial")
            self.assertTrue(any("coverage" in warning.lower() for warning in partial[metric_id].warnings))

        complete = AnalysisContext.from_messages(
            [row], AnalysisConfig(chat_coverage={"chat": CoverageWindow(start, end, "synthetic", True)})
        )
        computed = compute_media_reactions(complete)
        self.assertEqual(computed["h1"].status.value, "computed")
        self.assertEqual(computed["i23"].status.value, "computed")

    def test_e6_counts_flag_keycap_vs16_zwj_and_adjacent_clusters(self):
        text = "🇷🇺🇺🇸©️▶️1️⃣👨‍👩‍👧‍👦😀👍©©︎▶"
        result = compute_media_reactions(
            AnalysisContext.from_messages([make_message(1, "A", "2026-02-01T10:00:00", written_text=text)])
        )
        expected = {"🇷🇺", "🇺🇸", "©️", "▶️", "1️⃣", "👨‍👩‍👧‍👦", "😀", "👍"}
        self.assertEqual(result["e6"].value["count"], 8)
        self.assertEqual({row["emoji"] for row in result["e6"].value["top"]}, expected)
        self.assertEqual(result["e8"].value["unique"], sorted(expected))
        self.assertEqual(result["e6"].status.value, "partial")
        self.assertTrue(any("unsupported Unicode emoji" in warning for warning in result["e6"].warnings))

    def test_sticker_and_gif_identity_uses_explicit_ids_or_validated_hash_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            media_path = Path(temp_dir, "payload.bin")
            media_path.write_bytes(b"synthetic bytes")
            data = [
                make_message(1, "A", "2025-12-01T10:00:00", message_type="sticker", media_path=str(media_path), metadata={"sticker_id": "st-1", "sticker_set_id": "pack-1", "sticker_emoji": "😀"}),
                make_message(2, "A", "2025-12-01T10:01:00", message_type="sticker", media_path=str(media_path), metadata={"media_sha256": "a" * 64, "sticker_emoji": "😀"}),
                make_message(4, "A", "2025-12-01T10:01:30", message_type="sticker", media_path=str(media_path), metadata={"media_sha256": "not-a-hash"}),
                make_message(3, "B", "2025-12-01T10:02:00", message_type="animation", metadata={"file_id": "gif-1"}),
                make_message(5, "B", "2025-12-01T10:03:00", message_type="document", media_path=str(media_path), forward_kind=ForwardKind.OTHER),
                make_message(6, "B", "2025-12-01T10:04:00", message_type="document", media_path=str(media_path), forward_kind=ForwardKind.OTHER, metadata={"file_sha256": "b" * 64}),
            ]
            with patch("builtins.open", side_effect=AssertionError("analytics must not open media paths")):
                result = compute_media_reactions(AnalysisContext.from_messages(data))
            self.assertEqual(result["e10"].value["known_identity_sends"], 2)
            self.assertEqual(
                result["e10"].value["top"],
                [{"key": "sha256:" + "a" * 64, "count": 1}, {"key": "st-1", "count": 1}],
            )
            self.assertEqual(result["e10"].value["unknown_identity_sends"], 1)
            self.assertEqual(result["e11"].value["count"], 3)
            self.assertEqual(result["e11"].value["by_actor"], {"A": 3})
            self.assertEqual(result["e12"].value["top"][0]["pack_id"], "pack-1")
            self.assertEqual(result["e12"].value["top"][0]["count"], 1)
            self.assertEqual(result["e12"].value["unknown_pack_sends"], 2)
            self.assertEqual(result["e13"].value["top"][0]["key"], "gif-1")
            self.assertEqual(result["e13"].value["top"][0]["count"], 1)
            self.assertEqual(result["e13"].value["unknown_identity_sends"], 0)
            self.assertEqual(result["h14"].value["top"], [{"sha256": "b" * 64, "count": 1}])
            self.assertEqual(result["h14"].value["unknown_forward_files"], 1)

    def test_absolute_and_ancestor_symlink_media_paths_are_never_opened(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir, "target")
            target.mkdir()
            media = target / "payload.bin"
            media.write_bytes(b"synthetic bytes")
            paths = [str(media)]
            linked_parent = Path(temp_dir, "linked")
            try:
                linked_parent.symlink_to(target, target_is_directory=True)
                paths.append(str(linked_parent / "payload.bin"))
            except (OSError, NotImplementedError):
                pass
            data = [
                make_message(index, "A", f"2025-12-01T10:0{index}:00", message_type="sticker", media_path=path)
                for index, path in enumerate(paths, start=1)
            ]
            with patch("builtins.open", side_effect=AssertionError("analytics must not open media paths")):
                result = compute_media_reactions(AnalysisContext.from_messages(data))
            self.assertEqual(result["e10"].value["unknown_identity_sends"], len(paths))

    def test_sticker_and_gif_rankings_count_all_sends_and_cap_each_sender(self):
        messages = [
            make_message(index, "A", "2025-12-02T11:00:00", message_type="sticker",
                         metadata={"sticker_id": f"sticker-{index:02d}"})
            for index in range(1, 13)
        ] + [
            make_message(20, "B", "2025-12-02T11:00:00", message_type="sticker",
                         metadata={"sticker_id": "sticker-01"}),
            make_message(21, "B", "2025-12-02T11:00:00", message_type="animation",
                         metadata={"animation_id": "shared-gif"}),
            make_message(22, "A", "2025-12-02T11:00:00", message_type="gif",
                         metadata={"animation_id": "shared-gif"}),
            make_message(23, "B", "2025-12-02T11:00:00", message_type="gif"),
        ]
        result = compute_media_reactions(AnalysisContext.from_messages(messages))
        stickers, gifs = result["e10"].value, result["e13"].value
        self.assertEqual(stickers["total"], 13)
        self.assertEqual(stickers["top"][0], {"key": "sticker-01", "count": 2})
        self.assertEqual(stickers["by_actor"]["A"]["total"], 12)
        self.assertEqual(len(stickers["by_actor"]["A"]["top"]), 10)
        self.assertEqual(stickers["by_actor"]["B"]["top"], [{"key": "sticker-01", "count": 1}])
        self.assertEqual(gifs["total"], 3)
        self.assertEqual(gifs["by_actor"]["B"]["total"], 2)
        self.assertEqual(gifs["by_actor"]["B"]["unknown_identity_sends"], 1)
        self.assertEqual(gifs["by_actor"]["B"]["top"][0]["count"], 1)
        self.assertEqual(result["e13"].details["preview_keys_by_actor"]["B"], [messages[-3].key])

    def test_no_metadata_is_not_zero_and_outside_period_does_not_win_first(self):
        result = compute_media_reactions(
            AnalysisContext.from_messages(
                [
                    make_message(1, "A", "2025-11-30T23:59:59", message_type="photo"),
                    make_message(2, "A", "2025-12-01T00:00:00", message_type="unknown"),
                    make_message(3, "A", None, message_type="document"),
                ]
            )
        )
        self.assertEqual(result["i23"].value["message_keys"], [MessageKey(None, "chat", 2)])
        self.assertIsNone(result["h3"].value["known_bytes"] if result["h3"].denominator == 0 else None)
        self.assertIsNone(result["e14"].value["seconds"])

    def test_e14_accepts_unix_second_and_requires_target_and_event_coverage(self):
        start = dt("2025-12-01T10:00:00")
        end = dt("2025-12-01T10:00:20")
        target = MessageKey("acct-a", "chat", 1)
        reaction = Reaction(target, "👍", 1, "B", start + timedelta(seconds=2), "unix_second", "r1")
        message = Message(
            key=target, actor_id="A", chat_type="personal", timestamp=start,
            timestamp_precision="unix_second", message_type="text", reactions=(reaction,),
        )
        config = AnalysisConfig(
            timezone="Europe/Moscow", period_start=dt("2025-12-01T00:00:00"),
            period_end=dt("2027-01-01T00:00:00"),
            chat_coverage={("acct-a", "chat"): CoverageWindow(start, end, "synthetic", True)},
        )
        result = compute_media_reactions(AnalysisContext.from_messages([message], config))
        self.assertEqual(result["e14"].value["seconds"], 2)

        outside_reaction = Reaction(target, "👍", 1, "B", end, "unix_second", "r2")
        outside_message = Message(
            key=target, actor_id="A", chat_type="personal", timestamp=start,
            timestamp_precision="unix_second", message_type="text", reactions=(outside_reaction,),
        )
        result = compute_media_reactions(AnalysisContext.from_messages([outside_message], config))
        self.assertIsNone(result["e14"].value["seconds"])

    def test_duplicate_recent_reaction_records_count_once_and_missing_count_is_partial(self):
        key = MessageKey(None, "chat", 1)
        event = Reaction(key, "👍", None, "B", dt("2025-12-01T10:00:02"), "second", "r1")
        message = make_message(1, "A", "2025-12-01T10:00:00", reactions=(event, event))
        result = compute_media_reactions(AnalysisContext.from_messages([message]))
        self.assertEqual(result["e2"].value["confirmed_recent_events"], 1)
        self.assertEqual(result["e2"].value["snapshot_known_total"], 0)
        self.assertIsNone(result["e2"].value["snapshot_total"])
        self.assertEqual(result["e1"].status.value, "partial")
        self.assertEqual(result["e2"].status.value, "partial")


if __name__ == "__main__":
    unittest.main()

