"""Read Telegram Desktop JSON and normalize it for the analytics contract."""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..analytics.models import ForwardKind, Message, MessageKey, Reaction


def _read(path):
    raw = Path(path).read_bytes()
    def invalid_constant(_):
        raise ValueError('Non-finite number in JSON source')
    data = json.loads(raw.decode('utf-8-sig'), parse_constant=invalid_constant)
    if not isinstance(data, dict):
        raise ValueError('Unsupported Telegram export structure')
    if isinstance(data.get('messages'), list):
        return data, 'single_chat', [data], hashlib.sha256(raw).hexdigest()
    chats = data.get('chats')
    if isinstance(chats, dict) and isinstance(chats.get('list'), list):
        return data, 'full_account', chats['list'], hashlib.sha256(raw).hexdigest()
    raise ValueError('Unsupported Telegram export structure')


def _chat_id(chat, override):
    value = chat.get('id')
    if value is None or value == '':
        if not override:
            raise ValueError('Chat ID missing; explicit mapping required')
        value = override
    return str(value)


def _text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ''.join(x if isinstance(x, str) else x.get('text', '') if isinstance(x, dict) and isinstance(x.get('text'), str) else '' for x in value)
    return ''


def _date(value, zone):
    if value is None or value == '':
        return None, 'unknown'
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=zone)
        raw = str(value)
        precision = 'second' if len(raw.split('T')[-1].split(':')) >= 3 else 'minute'
        return parsed, precision
    except (TypeError, ValueError):
        return None, 'unknown'


def _timestamp(row, zone):
    raw = row.get('date_unixtime')
    if raw is not None:
        try:
            number = int(raw)
            return datetime.fromtimestamp(number, timezone.utc), 'second', 'date_unixtime', raw
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    date, precision = _date(row.get('date'), zone)
    return date, precision, 'date' if date else None, row.get('date')


def inspect_source(path, account_id=None, chat_id_override=None):
    _, fmt, chats, digest = _read(path)
    summaries = []
    for chat in chats:
        if not isinstance(chat, dict) or not isinstance(chat.get('messages'), list):
            continue
        messages = [m for m in chat['messages'] if isinstance(m, dict)]
        participants = {}
        usernames = {}
        asr_count = asr_present = 0
        dates = []
        timestamp_conflicts = 0
        for row in messages:
            actor = row.get('from_id')
            if actor is not None:
                participants[str(actor)] = row.get('from') or str(actor)
                username = row.get('from_username')
                if isinstance(username, str) and re.fullmatch(r'@?[A-Za-z0-9_]{1,32}', username):
                    usernames[str(actor)] = username.lstrip('@')
            asr = row.get('local_asr')
            if isinstance(asr, dict):
                asr_present += 1
                if asr.get('status') == 'completed' and isinstance(asr.get('text'), str) and asr['text'].strip():
                    asr_count += 1
            date, _, _, _ = _timestamp(row, ZoneInfo('Europe/Moscow'))
            iso_date, iso_precision = _date(row.get('date'), ZoneInfo('Europe/Moscow'))
            if date and iso_date and row.get('date_unixtime') is not None:
                tolerance = 60 if iso_precision == 'minute' else 1
                if abs((date - iso_date).total_seconds()) >= tolerance:
                    timestamp_conflicts += 1
            if date:
                dates.append(date.astimezone(timezone.utc).isoformat())
        chat_username = chat.get('username')
        summaries.append({'id': _chat_id(chat, chat_id_override), 'name': chat.get('name'),
                          **({'username': chat_username.lstrip('@')} if isinstance(chat_username, str)
                             and re.fullmatch(r'@?[A-Za-z0-9_]{1,32}', chat_username) else {}),
                          'type': chat.get('type', 'unknown'), 'message_count': len(messages),
                          'participants': [{'id': k, 'name': v, **({'username': usernames[k]} if k in usernames else {})}
                                             for k, v in participants.items()],
                          'asr_count': asr_count, 'asr_present': asr_present, 'timestamp_conflicts': timestamp_conflicts,
                          'date_min': min(dates) if dates else None, 'date_max': max(dates) if dates else None,
                          'media_count': sum(bool(m.get('file') or m.get('photo')) for m in messages)})
    return {'format': fmt, 'sha256': digest, 'account_id': account_id, 'chats': summaries,
            'enriched': any(c['asr_present'] for c in summaries)}


def _message_type(row):
    if row.get('type') == 'service':
        return 'service'
    media = row.get('media_type')
    if isinstance(media, str) and media:
        return {'audio_file': 'audio', 'animated': 'animation'}.get(media, media)
    if row.get('photo'):
        return 'photo'
    if row.get('file'):
        return 'file'
    return 'text' if row.get('type') in (None, 'message') else str(row.get('type'))


def load_messages(path, chat_id, account_id=None, chat_id_override=None, timezone='Europe/Moscow'):
    _, _, chats, digest = _read(path)
    selected = [c for c in chats if isinstance(c, dict) and isinstance(c.get('messages'), list) and _chat_id(c, chat_id_override) == str(chat_id)]
    if len(selected) != 1:
        raise ValueError('Selected chat is missing or ambiguous')
    chat = selected[0]
    zone = ZoneInfo(timezone)
    result = []
    seen = {}
    for row in chat['messages']:
        if not isinstance(row, dict) or row.get('id') is None:
            raise ValueError('Message ID missing; explicit mapping required')
        message_id = row['id']
        if isinstance(message_id, bool) or not isinstance(message_id, (str, int)) or str(message_id) == '':
            raise ValueError('Message ID invalid; explicit mapping required')
        canonical = json.dumps(row, sort_keys=True, ensure_ascii=False)
        if str(message_id) in seen:
            if seen[str(message_id)] != canonical:
                raise ValueError('Conflicting duplicate message ID; source requires review')
            continue
        seen[str(message_id)] = canonical
        if 'local_asr' in row and row['local_asr'] is not None and not isinstance(row['local_asr'], dict):
            raise ValueError('Invalid ASR record')
        if isinstance(row.get('local_asr'), dict) and row['local_asr'].get('status') == 'completed' and row['local_asr'].get('text') is not None and not isinstance(row['local_asr'].get('text'), str):
            raise ValueError('Invalid completed ASR text')
        key = MessageKey(account_id, str(chat_id), message_id)
        timestamp, precision, source, timestamp_raw = _timestamp(row, zone)
        actor = str(row['from_id']) if row.get('from_id') is not None else None
        forwarded = any(row.get(k) is not None for k in ('forwarded_from', 'forwarded_from_id', 'saved_from'))
        origin = str(row['forwarded_from_id']) if row.get('forwarded_from_id') is not None else None
        forward_kind = ForwardKind.NONE if not forwarded else ForwardKind.OWN if actor and actor == origin else ForwardKind.OTHER if origin else ForwardKind.UNKNOWN
        text = _text(row.get('text'))
        asr = row.get('local_asr') if isinstance(row.get('local_asr'), dict) else {}
        status = asr.get('status')
        spoken_text = asr.get('text')
        spoken = spoken_text if status == 'completed' and isinstance(spoken_text, str) and spoken_text.strip() else ''
        diagnostic = ('null_record' if 'local_asr' in row and row['local_asr'] is None else
                      'missing_completed_text' if status == 'completed' and asr.get('text') is None else
                      'empty_completed_text' if status == 'completed' and not spoken.strip() else None)
        reactions = []
        for reaction in row.get('reactions') or []:
            if not isinstance(reaction, dict):
                continue
            emoji = reaction.get('emoji') or reaction.get('document_id')
            if not emoji:
                continue
            count = reaction.get('count')
            count = count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None
            reactions.append(Reaction(key, str(emoji), snapshot_count=count, is_custom=bool(reaction.get('document_id'))))
            for recent in reaction.get('recent') or []:
                if not isinstance(recent, dict):
                    continue
                date, rp = _date(recent.get('date'), zone)
                reactions.append(Reaction(key, str(emoji), actor_id=str(recent['from_id']) if recent.get('from_id') is not None else None, occurred_at=date, timestamp_precision=rp, is_custom=bool(reaction.get('document_id'))))
        duration = row.get('duration_seconds')
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not math.isfinite(duration) or duration < 0:
            duration = None
        size = row.get('file_size')
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            size = None
        edited, _, _, _ = _timestamp({'date_unixtime': row.get('edited_unixtime'), 'date': row.get('edited')}, zone)
        reply_id = row.get('reply_to_message_id')
        result.append(Message(key=key, actor_id=actor, actor_name=row.get('from'), chat_type={'personal_chat': 'personal', 'private_group': 'group', 'public_group': 'group', 'private_supergroup': 'group', 'public_supergroup': 'group'}.get(chat.get('type'), chat.get('type', 'unknown')),
                              timestamp=timestamp, timestamp_precision=precision, timestamp_source=source, timestamp_raw=timestamp_raw,
                              message_type=_message_type(row), written_text='' if forwarded else text,
                              forwarded_text=text if forwarded else '', spoken_text=spoken, asr_status=status,
                              asr_engine=asr.get('engine'), asr_model=asr.get('model'), asr_media_sha256=asr.get('media_sha256'),
                              asr_result_job_id=asr.get('result_job_id'), forward_kind=forward_kind, origin_actor_id=origin,
                              reply_to=MessageKey(account_id, str(chat_id), reply_id) if reply_id is not None else None,
                              reactions=tuple(reactions), duration_seconds=duration, media_size_bytes=size,
                              media_path=row.get('file') or row.get('photo'), media_type=row.get('media_type'),
                              media_mime_type=row.get('mime_type'), edited_at=edited, service=row.get('type') == 'service',
                              source_refs=(digest,), metadata={'telegram_raw': row, 'asr_diagnostic': diagnostic}))
    return result


def load_pair(raw_path, enriched_path, chat_id, account_id=None, chat_id_override=None, timezone='Europe/Moscow'):
    """Pair explicit copies only when their full original records agree."""
    from dataclasses import replace
    raw_messages = load_messages(raw_path, chat_id, account_id, chat_id_override, timezone)
    enriched_messages = load_messages(enriched_path, chat_id, account_id, chat_id_override, timezone)
    raw_by_key = {m.key: m for m in raw_messages}
    enriched_by_key = {m.key: m for m in enriched_messages}
    if raw_by_key.keys() != enriched_by_key.keys():
        raise ValueError('Different source history requires explicit reconciliation')
    result = []
    for enriched in enriched_messages:
        raw = raw_by_key[enriched.key]
        left = dict(raw.metadata['telegram_raw'])
        right = dict(enriched.metadata['telegram_raw'])
        if 'local_asr' in left:
            raise ValueError('Raw source contains ASR; source selection ambiguous')
        right.pop('local_asr', None)
        if json.dumps(left, sort_keys=True, ensure_ascii=False) != json.dumps(right, sort_keys=True, ensure_ascii=False):
            raise ValueError('Source conflict in original message fields')
        if 'local_asr' in enriched.metadata['telegram_raw']:
            from ..discovery import _kind
            reference = left.get('file')
            if (left.get('type') != 'message'
                    or not isinstance(left.get('from_id'), str) or not left['from_id']
                    or 'text' not in left or not isinstance(left['text'], (str, list))
                    or raw.timestamp is None
                    or not isinstance(reference, str) or not reference.strip()
                    or _kind(left) not in {'voice_message', 'audio_file', 'video_message', 'video_file'}):
                raise ValueError('Source identity incomplete for ASR pairing')
        result.append(replace(enriched, source_refs=tuple(dict.fromkeys(raw.source_refs + enriched.source_refs))))
    return result
