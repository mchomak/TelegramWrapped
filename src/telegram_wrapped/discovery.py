"""Local-only Telegram export inventory. Reports contain aggregate counts only."""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from zoneinfo import ZoneInfo

@dataclass
class Media:
    key: str
    chat_key: str
    message_id: str
    path: Path | None
    date: datetime
    duration_seconds: float | None
    sha256: str | None
    unavailable_reason: str | None
    source: dict

def parse_date(value, zone: ZoneInfo) -> datetime:
    if not isinstance(value, str):
        raise ValueError('invalid_date')
    try:
        result = datetime.fromisoformat(value)
    except (ValueError, OverflowError):
        raise ValueError('invalid_date') from None
    return result.replace(tzinfo=zone) if result.tzinfo is None else result.astimezone(zone)

def _message_date(message, export_tz, report_tz):
    if 'date_unixtime' in message and message['date_unixtime'] is not None:
        value = message['date_unixtime']
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            raise ValueError('invalid_date')
        try:
            return datetime.fromtimestamp(float(value), timezone.utc).astimezone(report_tz)
        except (ValueError, OverflowError, OSError):
            raise ValueError('invalid_date') from None
    return parse_date(message.get('date'), export_tz).astimezone(report_tz)

def _reparse(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & 0x400)

def _paths(root, report):
    excluded = {'.git', '.venv', '.autopilot', '.asr-smoke', '__pycache__', 'node_modules', 'models', 'data_local', 'output', 'private_transfer'}
    if any(_reparse(part) for part in (root, *root.parents)):
        report['unsafe_paths'] += 1
        return
    def onerror(_error):
        report['scan_errors'] += 1
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=onerror):
        base = Path(directory)
        safe = []
        for name in dirs:
            if name.lower() in excluded:
                continue
            try:
                if _reparse(base / name):
                    report['unsafe_paths'] += 1
                else:
                    safe.append(name)
            except OSError:
                report['unsafe_paths'] += 1
        dirs[:] = sorted(safe)
        for name in sorted(files):
            lower = name.lower()
            if lower == 'result.json':
                try:
                    if _reparse(base / name):
                        report['unsafe_paths'] += 1
                    else:
                        yield base / name
                except OSError:
                    report['unsafe_paths'] += 1
            elif lower.endswith('.html') and (lower.startswith('messages') or lower == 'result.html'):
                report['html_sources'] += 1
            elif re.fullmatch(r'result\d+\.json', lower):
                report['split_sources'] += 1

def _kind(message):
    kind = str(message.get('media_type', '')).lower()
    mime = str(message.get('mime_type', '')).lower()
    path = message.get('file')
    suffix = PureWindowsPath(path).suffix.lower() if isinstance(path, str) else ''
    if kind in {'sticker', 'animation', 'animated', 'photo'} or mime in {'image/gif', 'image/webp'} or suffix in {'.gif', '.webp'}:
        return None
    if message.get('type') == 'service' and not path:
        return None
    if mime and mime != 'application/octet-stream' and not mime.startswith(('audio/', 'video/')):
        return None
    if kind in {'voice_message', 'audio_file', 'video_message', 'video_file'}:
        return kind
    if mime.startswith('audio/') or suffix in {'.ogg', '.opus', '.mp3', '.m4a', '.wav', '.flac', '.aac'}:
        return 'audio_file'
    if mime.startswith('video/') or suffix in {'.mp4', '.mov', '.mkv', '.webm', '.avi'}:
        return 'video_file'
    return None

def _media_path(base, raw):
    if not isinstance(raw, str) or not raw.strip():
        return None, None, 'unavailable'
    if raw.startswith('(') or raw.lower().startswith(('file not included', 'not included')):
        return None, None, 'unavailable'
    win = PureWindowsPath(raw)
    if win.is_absolute() or win.drive or raw.startswith(('/', '\\')) or '\x00' in raw:
        return None, None, 'unsafe_path'
    parts = raw.replace('\\', '/').split('/')
    reserved = re.compile(r'^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', re.IGNORECASE)
    if any(part in {'..', ''} or ':' in part or (part != '.' and part.rstrip(' .') != part) or reserved.match(part) for part in parts):
        return None, None, 'unsafe_path'
    candidate = base
    try:
        for part in parts:
            if part == '.':
                continue
            candidate = candidate / part
            if _reparse(candidate):
                return None, None, 'unsafe_path'
        if not candidate.resolve().is_relative_to(base.resolve()):
            return None, None, 'unsafe_path'
        if not candidate.is_file():
            return None, None, 'missing'
        digest = hashlib.sha256()
        with candidate.open('rb') as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b''):
                digest.update(chunk)
        return candidate, digest.hexdigest(), None
    except FileNotFoundError:
        return None, None, 'missing'
    except (OSError, ValueError):
        return None, None, 'unavailable'

def _opaque(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()

def _peer_family(chat_type):
    if chat_type in ('personal_chat', 'bot_chat'):
        return 'user'
    if chat_type == 'private_group':
        return 'group'
    if chat_type in ('private_supergroup', 'public_supergroup', 'private_channel', 'public_channel'):
        return 'channel'
    return 'unknown'

def scan(root: Path, since: datetime, until: datetime | None, export_tz: ZoneInfo, report_tz: ZoneInfo) -> tuple[list[Media], dict]:
    root = Path(root).absolute()
    if str(root).startswith(('\\\\', '//')):
        raise ValueError('nonlocal_root')
    if not root.is_dir():
        raise ValueError('invalid_root')
    report = dict.fromkeys(('sources_found', 'sources_read', 'messages', 'invalid_records', 'invalid_dates', 'outside_period', 'unsupported_sources', 'invalid_json', 'html_sources', 'split_sources', 'unsafe_paths', 'scan_errors', 'excluded_media', 'duplicates', 'unverified_matches', 'conflicts', 'duration_unknown'), 0)
    report.update(media_by_type={}, availability={}, periods={}, duration_seconds=0.0)
    records = []
    identities = {}
    for result_file in _paths(root, report):
        report['sources_found'] += 1
        try:
            with result_file.open(encoding='utf-8-sig') as file:
                data = json.load(file)
        except (OSError, UnicodeError, json.JSONDecodeError):
            report['invalid_json'] += 1
            continue
        if isinstance(data, dict) and isinstance(data.get('messages'), list):
            chats = [data]
            structure = 'single_chat'
        elif isinstance(data, dict) and isinstance(data.get('chats'), dict) and isinstance(data['chats'].get('list'), list):
            chats = data['chats']['list']
            structure = 'account'
        else:
            report['unsupported_sources'] += 1
            continue
        report['sources_read'] += 1
        source_id = _opaque(os.path.normcase(str(result_file.resolve())))
        for index, chat in enumerate(chats):
            if not isinstance(chat, dict) or not isinstance(chat.get('messages'), list):
                report['invalid_records'] += 1
                continue
            chat_id = chat.get('id')
            chat_key = _peer_family(chat.get('type')) + ':' + str(chat_id) if isinstance(chat_id, (int, str)) and not isinstance(chat_id, bool) and str(chat_id) else 'source:' + _opaque(source_id, index)
            if chat_key.startswith('unknown:'):
                chat_key = 'unknown:' + source_id + ':' + str(chat_id)
            for message in chat['messages']:
                report['messages'] += 1
                if not isinstance(message, dict):
                    report['invalid_records'] += 1
                    continue
                kind = _kind(message)
                if kind is None:
                    report['excluded_media'] += 1
                    continue
                message_id = message.get('id')
                if not isinstance(message_id, (int, str)) or isinstance(message_id, bool) or not str(message_id):
                    report['invalid_records'] += 1
                    continue
                try:
                    date = _message_date(message, export_tz, report_tz)
                except ValueError:
                    report['invalid_dates'] += 1
                    continue
                if date < since or (until is not None and date >= until):
                    report['outside_period'] += 1
                    continue
                duration = message.get('duration_seconds')
                if isinstance(duration, bool) or not isinstance(duration, (float, int)) or not math.isfinite(duration) or duration < 0:
                    duration = None
                else:
                    duration = float(duration)
                path, sha, reason = _media_path(result_file.parent, message.get('file'))
                message_id = str(message_id)
                sender_id = message.get('from_id')
                sender_id = str(sender_id) if isinstance(sender_id, (str, int)) and not isinstance(sender_id, bool) else None
                mime = message.get('mime_type')
                source = {'source_id': source_id, 'export_path': str(result_file.relative_to(root)).replace('\\', '/'), 'chat_id': str(chat_id) if chat_id is not None else None, 'chat_key': chat_key, 'message_id': message_id, 'sender_id': sender_id, 'date': date.isoformat(), 'media_type': kind, 'mime_type': mime if isinstance(mime, str) else None, 'structure': structure, 'file': message.get('file') if reason in (None, 'missing') else None}
                item = Media('', chat_key, message_id, path, date, duration, sha, reason, source)
                identity = (chat_key, message_id)
                variants = identities.setdefault(identity, [])
                candidates = [old for old in variants if old.date == date and old.duration_seconds == duration and old.source['media_type'] == kind and old.source['sender_id'] == sender_id and old.source['mime_type'] == source['mime_type'] and (old.sha256 == sha or old.sha256 is None or sha is None)]
                match = candidates[0] if len(candidates) == 1 else None
                if match is not None:
                    report['duplicates' if match.sha256 is not None and sha is not None else 'unverified_matches'] += 1
                    if match.sha256 is None and sha is not None:
                        match.path, match.sha256, match.unavailable_reason, match.source = path, sha, reason, source
                    continue
                if variants:
                    report['conflicts'] += 1
                variant = (sha or source_id) if variants else None
                item.key = _opaque(chat_key, message_id, date.astimezone(timezone.utc).isoformat(), kind, duration, sender_id, source['mime_type'], variant)
                variants.append(item)
                records.append(item)
    records.sort(key=lambda item: (item.date, item.chat_key, item.message_id, item.key))
    for item in records:
        for name, value in [('media_by_type', item.source['media_type']), ('availability', item.unavailable_reason or 'available'), ('periods', item.date.strftime('%Y-%m'))]:
            report[name][value] = report[name].get(value, 0) + 1
        if item.duration_seconds is None:
            report['duration_unknown'] += 1
        else:
            report['duration_seconds'] += item.duration_seconds
    return records, report
