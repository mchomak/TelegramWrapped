from datetime import datetime, timedelta, timezone

from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow, Message, MessageKey, Reaction
from telegram_wrapped.analytics.responses import analyze_responses


UTC = timezone.utc
START = datetime(2025, 12, 1, tzinfo=UTC)
END = datetime(2027, 1, 1, tzinfo=UTC)
BASE = datetime(2026, 2, 18, 7, 0, tzinfo=UTC)


def msg(mid, actor, second, *, chat="c1", account=None, reply=None, reactions=(), chat_type="personal", precision="second"):
    return Message(
        key=MessageKey(account, chat, mid),
        actor_id=actor,
        actor_name=actor,
        chat_type=chat_type,
        timestamp=BASE + timedelta(seconds=second) if second is not None else None,
        timestamp_precision=precision if second is not None else "unknown",
        timestamp_raw=second,
        message_type="text",
        written_text="synthetic",
        spoken_text=None,
        asr_status=None,
        forward_kind="none",
        origin_actor_id=None,
        reply_to=reply,
        reactions=tuple(reactions),
        duration_seconds=None,
        service=False,
    )


def config(**kwargs):
    chat_coverage = kwargs.pop("chat_coverage", {})
    return AnalysisConfig(
        timezone="UTC",
        period_start=START,
        period_end=END,
        gap_seconds=10800,
        long_gap_seconds=86400,
        owner_id="A",
        mode="combined",
        chat_coverage=chat_coverage,
        **kwargs,
    )


def test_implicit_reply_uses_next_turn_and_last_source_message_timestamp():
    result = analyze_responses([msg(1, "A", 0), msg(2, "A", 10), msg(3, "B", 60)], config())

    assert len(result.selected) == 1
    response = result.selected[0]
    assert (response.kind, response.elapsed_seconds, response.responding_actor_id) == ("implicit", 50, "B")
    assert response.source_turn_id == result.turns[0].turn_id
    assert len(result.selected_by_kind["implicit"]) == 1


def test_explicit_reply_to_older_message_uses_target_timestamp():
    messages = [
        msg(1, "A", 0),
        msg(2, "A", 10),
        msg(3, "B", 60, reply=MessageKey(None, "c1", 1)),
    ]

    result = analyze_responses(messages, config())

    assert len(result.selected) == 1
    assert (result.selected[0].kind, result.selected[0].elapsed_seconds) == ("explicit", 60)


def test_reaction_beats_later_message_as_first_response_for_turn_and_actor():
    target_key = MessageKey(None, "c1", 2)
    reaction = Reaction(
        target_key=target_key,
        emoji="👍",
        snapshot_count=1,
        actor_id="B",
        occurred_at=BASE + timedelta(seconds=20),
        timestamp_precision="second",
        reaction_id="r1",
    )
    result = analyze_responses([msg(1, "A", 0), msg(2, "A", 10, reactions=(reaction,)), msg(3, "B", 60)], config())

    assert len(result.selected) == 1
    assert (result.selected[0].kind, result.selected[0].elapsed_seconds, result.selected[0].event_id) == ("reaction", 10, "r1")
    assert len(result.selected_by_kind["reaction"]) == 1
    assert len(result.selected_by_kind["implicit"]) == 1


def test_equal_time_precedence_explicit_then_reaction_then_implicit():
    reaction = Reaction(MessageKey(None, "c1", 1), "👍", 1, "B", BASE + timedelta(seconds=20), "second", "r1")
    result = analyze_responses(
        [msg(1, "A", 0, reactions=(reaction,)), msg(2, "B", 20, reply=MessageKey(None, "c1", 1)), msg(3, "B", 21)],
        config(),
    )

    assert len(result.selected) == 1
    assert result.selected[0].kind == "explicit"
    assert result.selected[0].elapsed_seconds == 20


def test_reaction_without_actor_or_timestamp_does_not_create_timed_response():
    target_key = MessageKey(None, "c1", 1)
    reaction = Reaction(target_key, "👍", 4, None, None, None, None)
    result = analyze_responses([msg(1, "A", 0, reactions=(reaction,)), msg(2, "B", 50)], config())

    assert [(r.kind, r.elapsed_seconds) for r in result.selected] == [("implicit", 50)]
    assert any(item.reason == "reaction_missing_actor_or_timestamp" for item in result.exclusions)


def test_group_chat_has_no_implicit_response_but_keeps_explicit_reply():
    result = analyze_responses([msg(1, "A", 0, chat_type="group"), msg(2, "B", 50, chat_type="group")], config())

    assert result.selected == ()
    assert any(item.reason == "implicit_disabled_for_group" for item in result.exclusions)


def test_session_splits_at_exact_gap_and_turns_do_not_cross_sessions():
    result = analyze_responses([msg(1, "A", 0), msg(2, "B", 10800)], config())

    assert len(result.sessions) == 2
    assert len(result.turns) == 2
    assert result.selected == ()


def test_period_end_is_exclusive_and_missing_precision_is_excluded_for_latency():
    end_seconds = int((END - BASE).total_seconds())
    result = analyze_responses(
        [msg(1, "A", 0), msg(2, "B", end_seconds), msg(3, "A", 1, precision="minute"), msg(4, "B", 30, precision="minute")],
        config(),
    )

    assert not any(r.event_id == "3" or r.event_id == "4" for r in result.selected)
    assert any(item.reason == "outside_period_context_only" for item in result.exclusions)
    assert any(item.reason == "insufficient_timestamp_precision" for item in result.exclusions)


def test_unresolved_explicit_target_is_not_reclassified_as_implicit():
    missing_target = MessageKey(None, "c1", 999)
    result = analyze_responses([msg(1, "A", 0), msg(2, "B", 60, reply=missing_target)], config())

    assert result.selected == ()
    assert any(item.reason == "explicit_target_unavailable" for item in result.exclusions)


def test_conflicting_message_id_copies_are_excluded_instead_of_picking_one():
    conflict = msg(1, "A", 0)
    changed_copy = msg(1, "A", 0, chat_type="group")
    result = analyze_responses([conflict, changed_copy, msg(2, "B", 60)], config())

    assert len(result.sessions) == 1
    assert result.sessions[0].message_keys == (MessageKey(None, "c1", 2),)
    assert result.selected == ()
    assert any(item.reason == "duplicate_key_conflict" for item in result.exclusions)


def test_group_explicit_reply_is_supported_while_group_implicit_is_disabled():
    target = MessageKey(None, "c1", 1)
    result = analyze_responses(
        [msg(1, "A", 0, chat_type="group"), msg(2, "B", 60, chat_type="group", reply=target)],
        config(),
    )

    assert [(item.kind, item.elapsed_seconds) for item in result.selected] == [("explicit", 60)]


def test_cross_session_explicit_reply_is_retained_as_exclusion():
    target = MessageKey(None, "c1", 1)
    result = analyze_responses(
        [msg(1, "A", 0), msg(2, "B", 10800, reply=target)],
        config(),
    )

    assert result.selected == ()
    assert any(item.reason == "late_or_cross_session" for item in result.exclusions)


def test_tuple_key_coverage_does_not_report_archive_coverage_unknown():
    start = BASE
    end = BASE + timedelta(minutes=2)
    result = analyze_responses(
        [msg(1, "A", 0, account="acct"), msg(2, "B", 10, account="acct")],
        config(chat_coverage={
            ("acct", "c1"): CoverageWindow(start, end, "synthetic", True)
        }),
    )

    assert len(result.selected) == 1
    assert result.selected[0].warning is None

