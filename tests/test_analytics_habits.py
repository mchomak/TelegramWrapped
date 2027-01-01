from datetime import datetime, timedelta, timezone

from telegram_wrapped.analytics.context import AnalysisContext
from telegram_wrapped.analytics.habits import compute_habits
from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow, Message, MessageKey, Reaction
from telegram_wrapped.analytics.responses import analyze_responses


UTC = timezone.utc
PERIOD_START = datetime(2025, 12, 1, tzinfo=UTC)
PERIOD_END = datetime(2027, 1, 1, tzinfo=UTC)
BASE = datetime(2026, 2, 1, 9, 0, tzinfo=UTC)


def make_message(mid, actor, second, text="", *, reply=None, edited=None, chat="pair", precision="second", kind="private"):
    return Message(
        key=MessageKey(None, chat, mid),
        actor_id=actor,
        actor_name=actor,
        chat_type=kind,
        timestamp=BASE + timedelta(seconds=second) if second is not None else None,
        timestamp_precision=precision if second is not None else "missing",
        message_type="text",
        written_text=text,
        reply_to=reply,
        edited_at=BASE + timedelta(seconds=edited) if edited is not None else None,
    )


def full_config(**kwargs):
    return AnalysisConfig(
        timezone="UTC",
        period_start=PERIOD_START,
        period_end=PERIOD_END,
        owner_id="A",
        chat_coverage={"pair": CoverageWindow(PERIOD_START, PERIOD_END, "synthetic", True)},
        **kwargs,
    )


def complete_fixture():
    first_key = MessageKey(None, "pair", 1)
    return [
        make_message(1, "A", 0, "Почему?"),
        make_message(2, "A", 10, "Ты как"),
        make_message(3, "B", 12, "Да, хорошо?", reply=first_key),
        make_message(4, "B", 13, "угу", edited=13),
        make_message(5, "A", 10813, "дальше"),
        make_message(6, "B", 10814, "ок"),
        make_message(7, "A", 97214, "привет"),
    ]


def test_d1_to_d19_have_manual_expected_values_on_complete_synthetic_chat():
    first_key = MessageKey(None, "pair", 1)
    context = AnalysisContext.from_messages(complete_fixture(), full_config())
    results = compute_habits(context)

    assert set(results) == {f"d{i}" for i in range(1, 20)}
    assert results["d1"].value["by_actor"] == {"A": 3}
    assert results["d1"].value["eligible_sessions"] == 3
    assert results["d2"].value["by_actor"] == {"A": 1, "B": 2}
    assert results["d2"].value["eligible_sessions"] == 3
    assert results["d3"].value["median_seconds"] == 12
    assert results["d3"].value["by_kind"]["explicit"]["median_seconds"] == 12
    assert results["d4"].value == {
        "fast_count": 1, "eligible_count": 1, "fraction": 1.0, "threshold_seconds": 60,
        "by_actor": {"B": {"fast_count": 1, "eligible_count": 1}},
    }
    assert results["d5"].value["max_seconds"] == 12
    assert results["d5"].value["winners"][0]["target_key"] == first_key
    assert results["d6"].value["maximum_messages"] == 2
    assert {item["actor_id"] for item in results["d6"].value["leaders"]} == {"A", "B"}
    assert results["d7"].value["by_actor"]["A"]["multi_message_turns"] == 1
    assert results["d7"].value["by_actor"]["A"]["turn_count"] == 3
    assert results["d7"].value["by_actor"]["A"]["fraction"] == 1 / 3
    assert results["d7"].value["by_actor"]["B"]["multi_message_turns"] == 1
    assert results["d7"].value["by_actor"]["B"]["turn_count"] == 2
    assert results["d7"].value["by_actor"]["B"]["fraction"] == 1 / 2
    assert results["d8"].value["session_count"] == 3
    assert results["d8"].value["incomplete_boundary_sessions"] == 0
    assert results["d9"].value["duration_seconds"] == 13
    assert results["d9"].value["winners"][0]["message_count"] == 4
    assert results["d10"].value["message_count"] == 4
    assert results["d10"].value["winners"][0]["duration_seconds"] == 13
    assert results["d10"].value["winners"][0]["start_at"] == complete_fixture()[0].timestamp.isoformat()
    assert results["d10"].value["winners"][0]["end_at"] == complete_fixture()[3].timestamp.isoformat()
    assert results["d11"].value["by_chat"][":pair"]["longest_streak_days"] == 2
    assert results["d12"].value["max_internal_gap_seconds"] == 86400
    assert results["d12"].value["longest_gap"]["from_key"] == MessageKey(None, "pair", 6)
    assert results["d13"].value["by_actor"] == {"A": 1}
    assert results["d14"].value["reply_count"] == 1
    assert results["d14"].value["resolved_count"] == 1
    assert results["d15"].value["by_actor"]["A"] == {"written_questions": 1, "spoken_questions": 0, "total_candidates": 1}
    assert results["d15"].value["by_actor"]["B"]["written_questions"] == 1
    assert results["d16"].value["characters"] == 11
    assert results["d16"].value["winners"][0]["key"] == MessageKey(None, "pair", 3)
    assert results["d17"].value["by_actor"]["A"]["written_nonempty_mean_chars"] == 6.25
    assert results["d17"].value["by_actor"]["B"]["written_nonempty_mean_chars"] == 16 / 3
    assert results["d18"].value["by_actor"] == {"B": 1}
    assert results["d19"].value["pair_count"] == 3
    assert results["d19"].value["unique_message_count"] == 5


def test_unknown_coverage_and_empty_observations_do_not_become_confident_zeroes():
    context = AnalysisContext.from_messages([], AnalysisConfig(timezone="UTC"))
    results = compute_habits(context)

    assert results["d3"].value["median_seconds"] is None
    assert results["d4"].value["fraction"] is None
    assert results["d5"].value["max_seconds"] is None
    assert results["d9"].value["duration_seconds"] is None
    assert results["d12"].value["max_internal_gap_seconds"] is None
    assert results["d3"].status.value == "unavailable"


def test_habit_status_reflects_declared_period_coverage():
    rows = [make_message(1, "A", 0, "hello")]
    incomplete_config = AnalysisConfig(
        timezone="UTC", period_start=PERIOD_START, period_end=PERIOD_END,
        chat_coverage={"pair": CoverageWindow(PERIOD_START, PERIOD_END, "synthetic", False)},
    )
    incomplete = compute_habits(AnalysisContext.from_messages(rows, incomplete_config))["d16"]
    assert incomplete.status.value == "partial"
    assert any("coverage" in warning.lower() for warning in incomplete.warnings)

    complete_config = AnalysisConfig(
        timezone="UTC", period_start=PERIOD_START, period_end=PERIOD_END,
        chat_coverage={"pair": CoverageWindow(PERIOD_START, PERIOD_END, "synthetic", True)},
    )
    complete = compute_habits(AnalysisContext.from_messages(rows, complete_config))["d16"]
    assert complete.status.value == "computed"


def test_reply_target_missing_is_reported_separately_and_not_counted_as_resolved():
    target = MessageKey(None, "pair", 900)
    context = AnalysisContext.from_messages(
        [make_message(1, "A", 0, "текст"), make_message(2, "B", 5, "ответ", reply=target)],
        full_config(),
    )
    result = compute_habits(context)["d14"]

    assert result.value["reply_count"] == 1
    assert result.value["resolved_count"] == 0
    assert result.value["unresolved_count"] == 1


def test_d19_requires_known_second_precision_and_does_not_pair_same_author_messages():
    context = AnalysisContext.from_messages(
        [
            make_message(1, "A", 0, "a"),
            make_message(2, "A", 1, "b"),
            make_message(3, "B", 5, "c", precision="minute"),
        ],
        full_config(),
    )
    result = compute_habits(context)["d19"]

    assert result.value["pair_count"] == 0
    assert result.value["unique_message_count"] == 0
    assert result.status.value == "partial"


def test_response_coverage_uses_composite_account_chat_key():
    account_a_target = MessageKey("acct-a", "same-chat", 1)
    account_b_target = MessageKey("acct-b", "same-chat", 1)
    start = BASE
    end = BASE + timedelta(seconds=100)
    config = AnalysisConfig(
        timezone="UTC",
        period_start=PERIOD_START,
        period_end=PERIOD_END,
        chat_coverage={
            ("acct-a", "same-chat"): CoverageWindow(start, end, "a", True),
            ("acct-b", "same-chat"): CoverageWindow(start + timedelta(seconds=30), end, "b", True),
        },
    )
    messages = [
        Message(key=account_a_target, actor_id="A", chat_type="personal", timestamp=BASE, timestamp_precision="second"),
        Message(key=MessageKey("acct-a", "same-chat", 2), actor_id="B", chat_type="personal", timestamp=BASE+timedelta(seconds=10), timestamp_precision="second"),
        Message(key=account_b_target, actor_id="A", chat_type="personal", timestamp=BASE, timestamp_precision="second"),
        Message(key=MessageKey("acct-b", "same-chat", 2), actor_id="B", chat_type="personal", timestamp=BASE+timedelta(seconds=10), timestamp_precision="second"),
    ]

    result = analyze_responses(messages, config)

    assert [(item.chat_id, item.elapsed_seconds) for item in result.selected] == [("acct-a\x1fsame-chat", 10)]
    assert any(item.reason == "outside_coverage" and item.target_key == account_b_target for item in result.exclusions)


def test_d12_includes_25_hour_internal_silence_and_d13_marks_long_pause():
    context = AnalysisContext.from_messages(
        [make_message(1, "A", 0), make_message(2, "B", 25 * 3600)],
        full_config(),
    )

    results = compute_habits(context)

    assert results["d12"].value["max_internal_gap_seconds"] == 25 * 3600
    assert results["d12"].value["longest_gap"]["from_key"] == MessageKey(None, "pair", 1)
    assert len(results["d12"].value["long_pauses_separate"]) == 1
    assert results["d13"].value["by_actor"] == {"B": 1}

