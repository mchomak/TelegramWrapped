"""Create and verify local copies of Telegram exports with verified ASR text."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo
from .discovery import _kind, _media_path, _message_date, _opaque, _peer_family

FIELD = 'local_asr'
MATCH_FIELDS = ('chat_key', 'message_id', 'sender_id', 'date', 'media_type', 'file')

def choose_transcript(source, sha, rows):
    matches = [r for r in rows if r.get('status') == 'completed'
        and r.get('source_sha256') == sha
        and all(r.get('source', {}).get(k) == source.get(k) for k in MATCH_FIELDS)]
    texts = {r.get('text') for r in matches if isinstance(r.get('text'), str) and r.get('text').strip()}
    return matches[0] if len(texts) == 1 and matches and matches[0].get('text') in texts else None

def load_results(db_path, result_dir):
    records = {}
    db = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        for job, digest in db.execute("SELECT id,result_hash FROM jobs WHERE status='completed'"):
            if not all(isinstance(v, str) and len(v) == 64 and all(c in '0123456789abcdef' for c in v) for v in (job, digest)):
                raise ValueError('invalid_index')
            path = result_dir / (job + '.' + digest + '.json')
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('invalid_result_hash')
            row = json.loads(data)
            if row.get('job_id') != job or row.get('status') != 'completed':
                raise ValueError('invalid_result')
            source = row.get('source', {})
            records.setdefault((source.get('source_id'), source.get('chat_key'), source.get('message_id')), []).append(row)
    finally:
        db.close()
    return records

def enrich(source_path, root, records):
    data = json.loads(source_path.read_text(encoding='utf-8-sig'))
    if isinstance(data.get('messages'), list):
        chats = [data]
    elif isinstance(data.get('chats'), dict) and isinstance(data['chats'].get('list'), list):
        chats = data['chats']['list']
    else:
        raise ValueError('unsupported_export')
    source_id = _opaque(os.path.normcase(str(source_path.resolve())))
    zone = ZoneInfo('Europe/Moscow')
    stats = {'messages': 0, 'inserted': 0, 'unmatched': 0, 'ambiguous': 0}
    for index, chat in enumerate(chats):
        if not isinstance(chat, dict) or not isinstance(chat.get('messages'), list):
            raise ValueError('unsupported_chat')
        chat_id = chat.get('id')
        chat_key = _peer_family(chat.get('type')) + ':' + str(chat_id) if isinstance(chat_id, (int, str)) and not isinstance(chat_id, bool) and str(chat_id) else 'source:' + _opaque(source_id, index)
        if chat_key.startswith('unknown:'):
            chat_key = 'unknown:' + source_id + ':' + str(chat_id)
        seen = set()
        for message in chat['messages']:
            stats['messages'] += 1
            if not isinstance(message, dict):
                continue
            if FIELD in message:
                raise ValueError('field_already_exists')
            mid = message.get('id')
            if not isinstance(mid, (int, str)) or isinstance(mid, bool):
                continue
            mid = str(mid)
            if mid in seen:
                raise ValueError('duplicate_message_id')
            seen.add(mid)
            candidates = records.get((source_id, chat_key, mid), [])
            if not candidates:
                continue
            kind = _kind(message)
            try:
                date = _message_date(message, zone, zone).isoformat()
            except ValueError:
                stats['unmatched'] += 1
                continue
            path, sha, reason = _media_path(source_path.parent, message.get('file'))
            sender = message.get('from_id')
            sender = str(sender) if isinstance(sender, (str, int)) and not isinstance(sender, bool) else None
            source = {'chat_key': chat_key, 'message_id': mid, 'sender_id': sender, 'date': date, 'media_type': kind, 'file': message.get('file')}
            result = choose_transcript(source, sha, candidates) if path and not reason else None
            if result is None:
                stats['ambiguous' if len(candidates) > 1 else 'unmatched'] += 1
                continue
            message[FIELD] = {'text': result['text'], 'status': 'completed', 'engine': 'faster-whisper',
                'model': result.get('model_name'), 'media_sha256': sha,
                'result_job_id': result['job_id']}
            stats['inserted'] += 1
    return data, stats

def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError('output_exists')
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
            name = file.name
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        # Hard link creates the destination only if it does not already exist.
        os.link(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=('create', 'verify'))
    p.add_argument('--root', type=Path, default=Path.cwd())
    p.add_argument('--export', required=True)
    p.add_argument('--destination', type=Path, default=Path('output/enriched'))
    a = p.parse_args()
    root = a.root.resolve()
    source = (root / a.export / 'result.json').resolve()
    if not source.is_relative_to(root) or not source.is_file():
        raise ValueError('invalid_source')
    dest = a.destination.resolve()
    if dest == root or source.is_relative_to(dest) or dest.is_relative_to(source.parent):
        raise ValueError('invalid_destination')
    relative = source.relative_to(root)
    output = dest / relative.parent / 'result.with-transcripts.json'
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    records = load_results(root / 'data_local/progress.sqlite3', root / 'output')
    expected, stats = enrich(source, root, records)
    if a.mode == 'create':
        atomic_write(output, expected)
    actual = json.loads(output.read_text(encoding='utf-8-sig'))
    if actual != expected or hashlib.sha256(source.read_bytes()).hexdigest() != before:
        raise ValueError('verification_failed')
    print(json.dumps({'mode':a.mode, **stats}, ensure_ascii=False))

if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        raise SystemExit('operation_failed')
