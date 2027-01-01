"""Reaction, emoji, media and first-message metrics (e*, h*, i23)."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import os
import re
import unicodedata
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .context import AnalysisContext
from .models import EvidenceRef, ForwardKind, MetricResult, MetricStatus, Message, MessageKey, Reaction

METHOD_VERSION = "media-reactions-1.2"
_URL = re.compile(r"(?i)(?:https?://[^\s<>\"'`]+|www\.[^\s<>\"'`]+|[\w.-]+\.[a-z]{2,}(?:/[^\s<>\"'`]*)?)")
_EMOJI = re.compile("[\\U0001F000-\\U0001FAFF\\u2600-\\u27BF\\u00A9\\u00AE\\u2122\\u25B6\\u25C0]")
_REGIONAL_INDICATOR = range(0x1F1E6, 0x1F200)
_KEYCAP_BASES = frozenset("#*0123456789")
_VS16_REQUIRED = frozenset({"©", "®", "™", "▶", "◀"})


def _result(context, metric_id, value, units, *, status=None, evidence=(), numerator=None, denominator=None, details=None, warnings=()):
    status = status or (MetricStatus.PARTIAL if context.coverage.conflicted_keys else MetricStatus.COMPUTED)
    result_warnings = tuple(warnings)
    if not context.messages and not context.coverage.declared_coverage_chat_ids and status in (MetricStatus.COMPUTED, MetricStatus.PARTIAL):
        status, value, numerator, denominator, evidence = MetricStatus.UNAVAILABLE, None, None, None, ()
        result_warnings += ("No messages or declared coverage available.",)
    if status == MetricStatus.COMPUTED and not context.coverage.period_coverage_complete:
        status = MetricStatus.PARTIAL
    if context.coverage.period_coverage_warning:
        result_warnings += (context.coverage.period_coverage_warning,)
    return MetricResult(metric_id, value, units, status, METHOD_VERSION,
                        scope={"period_start": context.config.period_start.isoformat(), "period_end": context.config.period_end.isoformat(), "timezone": context.config.timezone},
                        numerator=numerator, denominator=denominator, evidence=tuple(evidence),
                        coverage=context.coverage.dated_fraction, warnings=result_warnings, details=details or {})


def _within_declared_coverage(message: Message, instant: datetime, context: AnalysisContext) -> bool:
    windows = context.config.chat_coverage
    window = windows.get((message.key.account_id, message.key.chat_id))
    if window is None:
        window = windows.get(message.key.chat_id)
    return window is None or window.contains(instant)


def _has_second_precision(value: str | None) -> bool:
    if value is None:
        return False
    value = value.casefold().replace("-", "_")
    return value in {"second", "seconds", "second_precision", "unix_second", "1s", "s", "microsecond", "microseconds"}


def _unknown(message: Message, key: str) -> str | None:
    value = message.metadata.get(key)
    raw = message.metadata.get("telegram_raw")
    if value in (None, "") and isinstance(raw, dict):
        value = raw.get(key)
    return str(value) if type(value) in (str, int) and value != "" else None


_SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")


def _provided_sha256(message: Message) -> str | None:
    """Return a validated supplied digest; analytics never opens media paths."""
    candidates = (message.asr_media_sha256, _unknown(message, "media_sha256"),
                  _unknown(message, "file_sha256"), _unknown(message, "sha256"))
    for candidate in candidates:
        if candidate and _SHA256.fullmatch(candidate):
            return candidate.casefold()
    return None


def _identity(message: Message, explicit: tuple[str, ...]) -> str | None:
    for key in explicit:
        value = _unknown(message, key)
        if value:
            return str(value)
    digest = message.metadata.get("local_original_sha256") or _provided_sha256(message)
    return f"sha256:{digest.casefold()}" if isinstance(digest, str) and _SHA256.fullmatch(digest) else None


def _text_emoji(text: str) -> tuple[str, ...]:
    """Extract common Unicode emoji sequences without splitting flags/keycaps."""
    text = unicodedata.normalize("NFC", text)
    results: list[str] = []
    i = 0
    while i < len(text):
        code = ord(text[i])
        if code in _REGIONAL_INDICATOR:
            if i + 1 < len(text) and ord(text[i + 1]) in _REGIONAL_INDICATOR:
                results.append(text[i:i + 2])
                i += 2
            else:
                i += 1
            continue
        if text[i] in _KEYCAP_BASES:
            end = i + 1
            if end < len(text) and ord(text[end]) == 0xFE0F:
                end += 1
            if end < len(text) and ord(text[end]) == 0x20E3:
                results.append(text[i:end + 1])
                i = end + 1
                continue
        match = _EMOJI.match(text, i)
        if not match:
            i += 1
            continue
        start = i
        i = match.end()
        if i < len(text) and ord(text[i]) == 0xFE0E:
            i += 1
            continue
        if text[start] in _VS16_REQUIRED and (i >= len(text) or ord(text[i]) != 0xFE0F):
            continue
        while i < len(text):
            code = ord(text[i])
            if code in (0xFE0E, 0xFE0F) or 0x1F3FB <= code <= 0x1F3FF or 0xE0020 <= code <= 0xE007F:
                i += 1
                continue
            if code == 0x200D and i + 1 < len(text) and _EMOJI.match(text, i + 1):
                i += 1
                i += 1
                while i < len(text) and (ord(text[i]) in (0xFE0E, 0xFE0F) or 0x1F3FB <= ord(text[i]) <= 0x1F3FF):
                    i += 1
                continue
            break
        results.append(text[start:i])
    return tuple(results)


def _urls(message: Message) -> tuple[tuple[str, str], ...]:
    occurrences: list[tuple[int, int, str]] = []
    text = message.lexical_text("written")
    for match in _URL.finditer(text):
        raw = match.group(0).rstrip(".,!?;:)]}")
        occurrences.append((match.start(), match.start() + len(raw), raw))
    entities = message.metadata.get("text_entities", ())
    if isinstance(entities, (list, tuple)):
        for entity in entities:
            if not isinstance(entity, dict):
                continue
            raw = entity.get("url") or (entity.get("text") if entity.get("type") in {"url", "text_link"} else None)
            offset, length = entity.get("offset"), entity.get("length")
            if isinstance(raw, str) and isinstance(offset, int) and isinstance(length, int):
                occurrences.append((offset, offset + length, raw))
    seen: set[tuple[int, int]] = set()
    output: list[tuple[str, str]] = []
    for start, end, raw in sorted(occurrences):
        if (start, end) in seen:
            continue
        seen.add((start, end))
        parsed = urlsplit(raw if "://" in raw else f"https://{raw}")
        host = parsed.hostname
        if not host:
            continue
        try:
            host = host.encode("idna").decode("ascii").casefold()
        except UnicodeError:
            continue
        if host.startswith("www."):
            host = host[4:]
        output.append((host, raw))
    return tuple(output)


def _reaction_rows(context: AnalysisContext):
    # A recent-attribution row can repeat the same snapshot_count. Aggregate a
    # single count per (target, reaction key), and deduplicate recent records
    # independently by stable event ID (fallback actor/time tuple).
    snapshots: dict[tuple[MessageKey, str], int] = {}
    identified_by_event: dict[tuple, Reaction] = {}
    no_snapshot_keys: set[tuple[MessageKey, str]] = set()
    snapshot_evidence: dict[str, list[MessageKey]] = defaultdict(list)
    for reaction in context.reactions:
        key = (reaction.target_key, reaction.emoji)
        if reaction.snapshot_count is not None:
            snapshots[key] = max(snapshots.get(key, 0), reaction.snapshot_count)
        else:
            no_snapshot_keys.add(key)
        if reaction.actor_id is not None and reaction.occurred_at is not None:
            identity = reaction.reaction_id or (reaction.target_key, reaction.emoji, reaction.actor_id, reaction.occurred_at)
            identified_by_event[identity] = reaction
    identified = tuple(identified_by_event[key] for key in sorted(identified_by_event, key=str))
    counts_by_emoji: Counter = Counter()
    known_snapshot_targets: dict[str, list[MessageKey]] = defaultdict(list)
    for (target, emoji), count in snapshots.items():
        counts_by_emoji[emoji] += count
        known_snapshot_targets[emoji].append(target)
    unattributed = 0
    # The recent list is partial by definition. A remainder can only be
    # reported as a lower bound where count and identified details are known.
    identified_per_snapshot: Counter = Counter((r.target_key, r.emoji) for r in identified)
    for key, count in snapshots.items():
        unattributed += max(0, count - identified_per_snapshot[key])
    no_snapshot_keys.difference_update(snapshots)
    no_snapshot = len(no_snapshot_keys)
    incomplete = bool(no_snapshot_keys)
    return dict(counts_by_emoji), identified, unattributed, no_snapshot, known_snapshot_targets, incomplete


def _rank_media_sends(messages, identity_fields):
    def summarize(items, limit=None):
        groups = defaultdict(list)
        for message in items:
            identity = _identity(message, identity_fields)
            if identity:
                groups[identity].append(message.key)
        known = sum(map(len, groups.values()))
        ranks = sorted(groups, key=lambda key: (-len(groups[key]), key))[:limit]
        return {
            "total": len(items),
            "known_identity_sends": known,
            "unknown_identity_sends": len(items) - known,
            "top": [{"key": identity, "count": len(groups[identity])} for identity in ranks],
        }, [groups[identity][0] for identity in ranks]

    by_actor = defaultdict(list)
    for message in messages:
        by_actor[message.actor_id or "unknown"].append(message)
    value, preview_keys = summarize(messages)
    actor_values, actor_previews = {}, {}
    for actor, items in sorted(by_actor.items()):
        actor_values[actor], actor_previews[actor] = summarize(items, limit=10)
    value["by_actor"] = actor_values
    return value, {"preview_keys": preview_keys, "preview_keys_by_actor": actor_previews}


def compute_media_reactions(context: AnalysisContext) -> dict[str, MetricResult]:
    messages = tuple(context.messages)
    dated = tuple(message for message in messages if message.timestamp is not None)
    results: dict[str, MetricResult] = {}
    snapshots, identified, unattributed, no_snapshot, snapshot_evidence, reaction_unknown = _reaction_rows(context)
    reaction_counts = dict(sorted(snapshots.items()))
    custom_reactions = {reaction.emoji for reaction in context.reactions if reaction.is_custom}

    def reaction_ranking(counts):
        return [
            {"key": key, "count": count, "custom": key in custom_reactions or key.startswith("custom:")}
            for key, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
        ]

    actor_reaction_counts: dict[str, Counter] = defaultdict(Counter)
    for reaction in identified:
        actor_reaction_counts[reaction.actor_id][reaction.emoji] += 1
    actor_reaction_top = {
        actor: reaction_ranking(counts)
        for actor, counts in sorted(actor_reaction_counts.items())
    }
    results["e1"] = _result(context, "e1", {"top": reaction_ranking(reaction_counts), "snapshot": True, "by_actor": actor_reaction_top}, "reaction_snapshot_count", status=MetricStatus.PARTIAL if reaction_unknown else None, evidence=tuple(key for keys in snapshot_evidence.values() for key in keys), warnings=("Reactions are export-time snapshot tallies, not a complete event history.",))
    results["e2"] = _result(context, "e2", {"snapshot_total": sum(reaction_counts.values()) if not reaction_unknown else None, "snapshot_known_total": sum(reaction_counts.values()), "confirmed_recent_events": len(identified), "by_actor_recent_events": dict(sorted(Counter(reaction.actor_id for reaction in identified).items())), "unattributed_snapshot_count": unattributed, "missing_snapshot_count_rows": no_snapshot}, "reactions", status=MetricStatus.PARTIAL if reaction_unknown else None, numerator=sum(reaction_counts.values()), denominator=None if reaction_unknown else len(reaction_counts), evidence=tuple(EvidenceRef(r.target_key, r.reaction_id) for r in identified), warnings=("Recent identified actors are details of snapshot tallies and are not added to snapshot_count.",))
    e3 = {}
    for actor, counts in actor_reaction_counts.items():
        maximum = max(counts.values())
        leaders = sorted(key for key, count in counts.items() if count == maximum)
        e3[actor] = leaders[0] if len(leaders) == 1 else leaders
    results["e3"] = _result(context, "e3", {"by_actor": e3, "counts_by_actor": {actor: dict(sorted(counts.items())) for actor, counts in actor_reaction_counts.items()}}, "reaction_key", status=MetricStatus.PARTIAL if unattributed else None, evidence=tuple(EvidenceRef(r.target_key, r.reaction_id) for r in identified))
    results["e5"] = _result(context, "e5", {"by_actor": dict(sorted(Counter(reaction.actor_id for reaction in identified).items())), "unknown_actor_count": unattributed}, "confirmed_recent_reactions", status=MetricStatus.PARTIAL if unattributed else None, evidence=tuple(EvidenceRef(r.target_key, r.reaction_id) for r in identified))

    emoji_by_message: dict[MessageKey, tuple[str, ...]] = {}
    emoji_total: Counter = Counter()
    emoji_by_actor: dict[str, Counter] = defaultdict(Counter)
    for message in messages:
        clusters = _text_emoji(message.written_text)
        emoji_by_message[message.key] = clusters
        emoji_total.update(clusters)
        if message.actor_id is not None:
            emoji_by_actor[message.actor_id].update(clusters)
    emoji_top = sorted(emoji_total.items(), key=lambda pair: (-pair[1], pair[0]))
    emoji_note = "Common emoji sequences are counted; unsupported Unicode emoji sequences may be missed or split."
    emoji_warning = (emoji_note,)
    actor_emoji_top = {
        actor: [{"emoji": emoji, "count": count}
                for emoji, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))]
        for actor, counts in sorted(emoji_by_actor.items())
    }
    results["e6"] = _result(context, "e6", {"top": [{"emoji": emoji, "count": count} for emoji, count in emoji_top], "count": sum(emoji_total.values()), "by_actor": actor_emoji_top}, "text_emoji_clusters", status=MetricStatus.PARTIAL, evidence=tuple(message.key for message in messages if emoji_by_message[message.key]), warnings=emoji_warning)
    results["e7"] = _result(context, "e7", {"total": sum(emoji_total.values()), "by_actor": {actor: sum(counts.values()) for actor, counts in sorted(emoji_by_actor.items())}, "unknown_author_count": sum(len(emoji_by_message[message.key]) for message in messages if message.actor_id is None)}, "text_emoji_clusters", status=MetricStatus.PARTIAL, warnings=emoji_warning)
    results["e8"] = _result(context, "e8", {"unique_count": len(emoji_total), "unique": sorted(emoji_total), "by_actor": {actor: sorted(counts) for actor, counts in sorted(emoji_by_actor.items())}}, "unique_text_emoji_clusters", status=MetricStatus.PARTIAL, warnings=emoji_warning)
    max_emoji_count = max((len(clusters) for clusters in emoji_by_message.values()), default=None)
    max_emoji_messages = tuple(message for message in messages if max_emoji_count is not None and len(emoji_by_message[message.key]) == max_emoji_count and max_emoji_count > 0)
    zone = ZoneInfo(context.config.timezone)
    emoji_winners = [
        {"message_id": message.key.message_id, "actor_id": message.actor_id,
         "timestamp": message.timestamp.astimezone(zone).isoformat() if message.timestamp else None}
        for message in max_emoji_messages
    ]
    results["e9"] = _result(context, "e9", {"max_count": max_emoji_count if max_emoji_count and max_emoji_count > 0 else None, "message_keys": [message.key for message in max_emoji_messages], "winners": emoji_winners, "meaning": "emoji count, not emotional state"}, "text_emoji_clusters", status=MetricStatus.PARTIAL, evidence=tuple(message.key for message in max_emoji_messages), warnings=emoji_warning)

    stickers = tuple(message for message in messages if message.message_type == "sticker")
    sticker_ranks, sticker_previews = _rank_media_sends(stickers, ("sticker_id", "file_id", "file_unique_id"))
    results["e10"] = _result(context, "e10", sticker_ranks, "sticker_sends",
        status=MetricStatus.PARTIAL if sticker_ranks["unknown_identity_sends"] else None,
        evidence=tuple(message.key for message in stickers), details=sticker_previews)
    results["e11"] = _result(context, "e11", {"count": len(stickers), "by_actor": dict(sorted(Counter(message.actor_id or "unknown" for message in stickers).items()))}, "stickers", evidence=tuple(message.key for message in stickers))
    pack_counts: Counter = Counter()
    pack_names: dict[str, str] = {}
    pack_keys: dict[str, list[MessageKey]] = defaultdict(list)
    no_pack = 0
    for message in stickers:
        pack_name = _unknown(message, "sticker_set_name")
        pack_id = _unknown(message, "sticker_set_id") or pack_name
        if pack_id:
            pack_counts[pack_id] += 1
            pack_keys[pack_id].append(message.key)
            if pack_name:
                pack_names[pack_id] = pack_name
        else:
            no_pack += 1
    results["e12"] = _result(context, "e12", {"top": [{"pack_id": pack_id, "name": pack_names.get(pack_id), "count": count} for pack_id, count in sorted(pack_counts.items(), key=lambda pair: (-pair[1], pair[0]))], "unknown_pack_sends": no_pack}, "sticker_pack_sends", status=(MetricStatus.UNAVAILABLE if no_pack and not pack_counts else MetricStatus.PARTIAL if no_pack else None), evidence=tuple(key for keys in pack_keys.values() for key in keys))
    gifs = tuple(message for message in messages if message.message_type in {"animation", "gif"})
    gif_ranks, gif_previews = _rank_media_sends(gifs, ("file_unique_id", "file_id", "animation_id"))
    results["e13"] = _result(context, "e13", gif_ranks, "gif_sends",
        status=MetricStatus.PARTIAL if gif_ranks["unknown_identity_sends"] else None,
        evidence=tuple(message.key for message in gifs), details=gif_previews)
    response_delays = []
    message_by_key = {message.key: message for message in messages}
    for reaction in context.reactions:
        target = message_by_key.get(reaction.target_key)
        if target is None or target.timestamp is None or reaction.occurred_at is None or reaction.actor_id is None or target.actor_id == reaction.actor_id:
            continue
        if not _has_second_precision(reaction.timestamp_precision) or not _has_second_precision(target.timestamp_precision):
            continue
        seconds = (reaction.occurred_at - target.timestamp).total_seconds()
        if (
            0 <= seconds < context.config.gap_seconds
            and context.config.period_start <= reaction.occurred_at < context.config.period_end
            and context.config.period_start <= target.timestamp < context.config.period_end
            and _within_declared_coverage(target, reaction.occurred_at, context)
            and _within_declared_coverage(target, target.timestamp, context)
        ):
            response_delays.append((seconds, reaction, target))
    quickest = min((item[0] for item in response_delays), default=None)
    quickest_rows = [(reaction, target) for seconds, reaction, target in response_delays if seconds == quickest] if quickest is not None else []
    e14_unknown = any(reaction.actor_id is None or reaction.occurred_at is None or not _has_second_precision(reaction.timestamp_precision) for reaction in context.reactions)
    results["e14"] = _result(context, "e14", {"seconds": quickest, "responses": [{"target": target.key, "reaction_id": reaction.reaction_id, "actor_id": reaction.actor_id} for reaction, target in quickest_rows]}, "seconds", status=MetricStatus.PARTIAL if e14_unknown or context.coverage.conflicted_keys else None, evidence=tuple(EvidenceRef(target.key, reaction.reaction_id) for reaction, target in quickest_rows), warnings=("Some reaction records lack a dated, attributed event or second-level precision.",) if e14_unknown else ())

    results.update(_media_metrics(context, messages, dated))
    results["i23"] = _first_message(context, dated)
    return results


def _media_metrics(context, messages, dated):
    results = {}
    counts = Counter(message.message_type or "unknown" for message in messages)
    by_actor: dict[str, Counter] = defaultdict(Counter)
    for message in messages:
        by_actor[message.actor_id or "unknown"][message.message_type or "unknown"] += 1
    results["h1"] = _result(context, "h1", {"count": counts["photo"], "by_actor": {actor: count["photo"] for actor, count in sorted(by_actor.items())}}, "photos")
    video_types = {"video", "video_file"}
    results["h2"] = _result(context, "h2", {"count": sum(counts[kind] for kind in video_types), "by_type": {kind: counts[kind] for kind in sorted(video_types)}, "by_actor": {actor: sum(count[kind] for kind in video_types) for actor, count in sorted(by_actor.items())}}, "videos")
    size_candidates = [message for message in messages
                       if message.media_type or message.media_path or message.message_type not in {"text", "unknown"}]
    known_sizes = [message for message in size_candidates
                   if message.media_size_bytes is not None and message.media_size_bytes >= 0]
    size_sum = sum(message.media_size_bytes for message in known_sizes)
    candidate_count = Counter(message.actor_id or "unknown" for message in size_candidates)
    size_count, bytes_by_actor = Counter(), Counter()
    for message in known_sizes:
        actor = message.actor_id or "unknown"
        size_count[actor] += 1
        bytes_by_actor[actor] += message.media_size_bytes
    size_breakdown = {
        actor: {"known_bytes": bytes_by_actor[actor] if size_count[actor] else None,
                "known_size_messages": size_count[actor], "unknown_size_messages": count - size_count[actor]}
        for actor, count in sorted(candidate_count.items())
    }
    results["h3"] = _result(context, "h3", {
        "known_bytes": size_sum if known_sizes else None,
        "decimal_gigabytes": size_sum / 1_000_000_000 if known_sizes else None,
        "known_size_messages": len(known_sizes), "unknown_size_messages": len(size_candidates) - len(known_sizes),
        "by_actor": size_breakdown,
    }, "decimal_GB", status=MetricStatus.PARTIAL if len(known_sizes) < len(size_candidates) else (MetricStatus.UNAVAILABLE if not size_candidates else None),
        numerator=size_sum if known_sizes else None, denominator=len(size_candidates) or None,
        evidence=tuple(message.key for message in known_sizes))
    forwarded = tuple(message for message in messages if message.forward_kind != ForwardKind.NONE)
    results["h4"] = _result(context, "h4", {"forward_count": len(forwarded), "by_actor": dict(sorted(Counter(message.actor_id or "unknown" for message in forwarded).items())), "by_origin_kind": dict(sorted(Counter(message.forward_kind.value for message in forwarded).items()))}, "forwarded_messages", evidence=tuple(message.key for message in forwarded))
    link_rows = [(message, host, raw) for message in messages for host, raw in _urls(message)]
    results["h5"] = _result(context, "h5", {"total_occurrences": len(link_rows), "by_actor": dict(sorted(Counter(message.actor_id or "unknown" for message, _, _ in link_rows).items())), "forwarded_occurrences": sum(message.forward_kind != ForwardKind.NONE for message, _, _ in link_rows), "occurrences": [{"message_key": message.key, "host": host, "url": raw} for message, host, raw in link_rows]}, "url_occurrences", evidence=tuple(dict.fromkeys(message.key for message, _, _ in link_rows)))
    hosts = Counter(host for _, host, _ in link_rows)
    hosts_by_actor = defaultdict(Counter)
    for message, host, _ in link_rows:
        hosts_by_actor[message.actor_id or "unknown"][host] += 1
    def host_ranking(counts):
        return [{"host": host, "count": count} for host, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))]
    results["h6"] = _result(context, "h6", {"top": host_ranking(hosts),
        "by_actor": {actor: host_ranking(counts) for actor, counts in sorted(hosts_by_actor.items())}}, "URL_occurrences", evidence=tuple(dict.fromkeys(message.key for message, _, _ in link_rows)))
    docs = tuple(message for message in messages if message.message_type in {"document", "file"})
    by_format: Counter = Counter()
    for message in docs:
        mime = message.media_mime_type or _unknown(message, "mime_type")
        path = message.media_path or _unknown(message, "file_name")
        ext = os.path.splitext(path or "")[1].casefold().lstrip(".")
        by_format[mime or ext or "unknown"] += 1
    results["h11"] = _result(context, "h11", {"count": len(docs), "by_mime_or_extension": dict(sorted(by_format.items())), "by_actor": dict(sorted(Counter(message.actor_id or "unknown" for message in docs).items()))}, "documents", evidence=tuple(message.key for message in docs))
    media_types = {"photo", "video", "video_file", "video_message", "audio", "voice_message", "sticker", "animation", "gif", "document", "file"}
    dated_groups: dict[str, list[Message]] = defaultdict(list)
    zone = ZoneInfo(context.config.timezone)
    for message in dated:
        if message.message_type in media_types:
            dated_groups[message.timestamp.astimezone(zone).date().isoformat()].append(message)
    max_count = max((len(group) for group in dated_groups.values()), default=None)
    dates = sorted(day for day, group in dated_groups.items() if len(group) == max_count) if max_count is not None else []
    selected = tuple(message for day in dates for message in dated_groups[day])
    results["h13"] = _result(context, "h13", {"date": dates[0] if dates else None, "dates": dates, "count": max_count, "by_type": {day: dict(Counter(message.message_type for message in dated_groups[day])) for day in dates}}, "media_messages", evidence=tuple(message.key for message in selected))
    forwards = tuple(message for message in messages if message.forward_kind != ForwardKind.NONE)
    hashes: Counter = Counter()
    hash_keys: dict[str, list[MessageKey]] = defaultdict(list)
    unknown_forward_files = 0
    non_forward_files = 0
    for message in messages:
        if message.forward_kind == ForwardKind.NONE:
            if message.message_type in media_types and message.media_path:
                non_forward_files += 1
            continue
        digest = _provided_sha256(message)
        if digest:
            hashes[digest] += 1
            hash_keys[digest].append(message.key)
        else:
            unknown_forward_files += 1
    results["h14"] = _result(context, "h14", {"top": [{"sha256": digest, "count": count} for digest, count in sorted(hashes.items(), key=lambda pair: (-pair[1], pair[0]))], "unknown_forward_files": unknown_forward_files, "non_forward_files": non_forward_files}, "forwarded_file_sends", status=MetricStatus.PARTIAL if unknown_forward_files else None, evidence=tuple(key for keys in hash_keys.values() for key in keys))
    return results


def _first_message(context, dated):
    earliest = min((message.timestamp for message in dated), default=None)
    first = tuple(message for message in dated if message.timestamp == earliest) if earliest is not None else ()
    if not first:
        status = MetricStatus.UNAVAILABLE
    elif context.coverage.conflicted_keys or not context.coverage.period_coverage_complete:
        status = MetricStatus.PARTIAL
    else:
        status = MetricStatus.COMPUTED
    warning = "This is the earliest observed message in the configured window, not proof that the export starts at the true conversation beginning."
    return _result(context, "i23", {"timestamp": earliest.isoformat() if earliest else None, "message_keys": [message.key for message in first], "authors": sorted({message.actor_id or "unknown" for message in first})}, "message", status=status, evidence=tuple(message.key for message in first), warnings=(warning,) if first and not context.coverage.period_coverage_complete else ())
