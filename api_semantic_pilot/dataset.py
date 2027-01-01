"""Prepare one private, chronological slice with request-local aliases."""

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from telegram_wrapped.core.sources import inspect_source, load_messages

ZONE = ZoneInfo("Europe/Moscow")
CONTACT = re.compile(
    r"https?://[^\s<>]+|(?:t\.me|telegram\.me)/[^\s<>]+"
    r"|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\w)@[\w]{4,}"
    r"|(?<!\w)(?:\+\d|[78][ \t(]*\d)(?:[ \t().-]*\d){9,13}(?!\w)",
    re.IGNORECASE,
)


@dataclass
class Slice:
    rows: list
    originals: dict
    manifest: dict


def period(month):
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=ZONE)
    if start.strftime("%Y-%m") != month:
        raise ValueError("Month must use YYYY-MM")
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end


def read_slice(path, month, chat_id=None, extra_aliases=None, *, bounds=None):
    start, end = bounds if bounds is not None else period(month)
    source = inspect_source(path)
    chats = source["chats"]
    if chat_id is None:
        if len(chats) != 1:
            raise ValueError("Use --chat-id to pick exactly one chat")
        chat_id = chats[0]["id"]
    messages = load_messages(path, chat_id, timezone=ZONE.key)
    selected = sorted(
        (m for m in messages if not m.service and m.timestamp and start <= m.timestamp < end),
        key=lambda m: (m.timestamp, str(m.key.message_id).zfill(24)),
    )
    if not selected or not any(m.lexical_text("spoken") for m in selected):
        raise ValueError("The chosen slice must contain messages and completed ASR")

    ids = {m.key: index for index, m in enumerate(selected, 1)}
    actors = {}
    names = {}
    for message in selected:
        actor = message.actor_id
        if actor is not None:
            alias = actors.setdefault(actor, f"P{len(actors) + 1}")
            if message.actor_name:
                names.setdefault(message.actor_name.casefold(), alias)
    if extra_aliases:
        names.update({term.casefold(): alias for term, alias in extra_aliases.items()})
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(term) for term in sorted(names, key=len, reverse=True)) + r")(?!\w)",
        re.IGNORECASE,
    ) if names else None

    def redact(value):
        value = CONTACT.sub("[контакт]", value)
        return pattern.sub(lambda match: names.get(match.group().casefold(), "[имя]"), value) if pattern else value

    rows, originals = [], {}
    for message in selected:
        identifier = ids[message.key]
        local_time = message.timestamp.astimezone(ZONE)
        written = redact(message.lexical_text("written"))
        spoken = redact(message.lexical_text("spoken"))
        row = {"id": identifier, "a": actors.get(message.actor_id, "?"), "at": local_time}
        if written:
            row["w"] = written
        if spoken:
            row["s"] = spoken
        if message.reply_to is not None:
            row["r"] = ids.get(message.reply_to, "?")
        if message.message_type != "text":
            row["k"] = message.message_type
        if message.forward_kind.value != "none":
            row["f"] = message.forward_kind.value
        reactions = [
            [reaction.emoji, reaction.snapshot_count] for reaction in message.reactions
            if not reaction.is_custom and reaction.snapshot_count is not None
        ]
        if reactions:
            row["rx"] = reactions
        rows.append(row)
        originals[str(identifier)] = {
            "message_id": message.key.message_id, "chat_id": message.key.chat_id,
            "sent_at": local_time.isoformat(),
        }

    return Slice(rows, originals, {
        "source_sha256": source["sha256"],
        "start": start.isoformat(), "end_exclusive": end.isoformat(), "timezone": ZONE.key,
        "message_count": len(rows), "completed_asr_sent": sum("s" in row for row in rows),
        "observed_days": len({row["at"].date() for row in rows}),
        "undated_records_in_chat": sum(m.timestamp is None for m in messages),
        "replies_without_in_slice_parent": sum(row.get("r") == "?" for row in rows),
    })


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
