"""Private transactional SQLite source import; no source file is modified."""
from __future__ import annotations
import json
import hashlib
from contextlib import closing
from pathlib import Path
import sqlite3
from .sources import inspect_source, load_messages
from ..analytics.models import CoverageWindow

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS sources (id INTEGER PRIMARY KEY, sha256 TEXT NOT NULL, account_id TEXT NOT NULL, chat_id TEXT NOT NULL, UNIQUE(sha256, account_id, chat_id));
CREATE TABLE IF NOT EXISTS messages (source_id INTEGER NOT NULL REFERENCES sources(id), message_id TEXT NOT NULL, actor_id TEXT, timestamp TEXT, raw_json TEXT NOT NULL, PRIMARY KEY(source_id, message_id));
CREATE INDEX IF NOT EXISTS messages_actor ON messages(source_id, actor_id);
CREATE INDEX IF NOT EXISTS messages_timestamp ON messages(source_id, timestamp);
CREATE TABLE IF NOT EXISTS reactions (source_id INTEGER NOT NULL, message_id TEXT NOT NULL, position INTEGER NOT NULL, emoji TEXT NOT NULL, snapshot_count INTEGER, actor_id TEXT, occurred_at TEXT, PRIMARY KEY(source_id,message_id,position));
CREATE TABLE IF NOT EXISTS attachments (source_id INTEGER NOT NULL, message_id TEXT NOT NULL, media_path TEXT, media_type TEXT, mime TEXT, duration REAL, size INTEGER, PRIMARY KEY(source_id,message_id));
CREATE TABLE IF NOT EXISTS asr (source_id INTEGER NOT NULL, message_id TEXT NOT NULL, status TEXT, engine TEXT, model TEXT, media_sha256 TEXT, result_job_id TEXT, text TEXT, PRIMARY KEY(source_id,message_id));
PRAGMA user_version=1;
'''


def _migrate(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version not in (0, 1, 2):
        raise ValueError('Unsupported database schema version')
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    required = {'sources': {'id', 'sha256', 'account_id', 'chat_id'},
                'messages': {'source_id', 'message_id', 'actor_id', 'timestamp', 'raw_json'},
                'reactions': {'source_id', 'message_id', 'position', 'emoji', 'snapshot_count', 'actor_id', 'occurred_at'},
                'attachments': {'source_id', 'message_id', 'media_path', 'media_type', 'mime', 'duration', 'size'},
                'asr': {'source_id', 'message_id', 'status', 'engine', 'model', 'media_sha256', 'result_job_id', 'text'}}
    if version == 0 and tables:
        raise ValueError('Unknown nonempty database schema')
    if version in (1, 2):
        if version == 2:
            required.update({'participants': {'source_id', 'actor_id', 'display_name'},
                             'service_events': {'source_id', 'message_id'},
                             'coverage': {'source_id', 'start', 'end', 'source', 'complete'}})
        for table, columns in required.items():
            if table not in tables or {row[1] for row in db.execute(f'PRAGMA table_info({table})')} != columns:
                raise ValueError('Invalid database schema')
    if version == 2:
        return
    # Execute individual DDL statements inside the caller's transaction;
    # executescript would implicitly commit before running the migration.
    if version == 0:
        for statement in _SCHEMA.split(';'):
            if statement.strip() and 'PRAGMA user_version' not in statement:
                db.execute(statement)
    db.execute('CREATE TABLE participants (source_id INTEGER NOT NULL REFERENCES sources(id), actor_id TEXT NOT NULL, display_name TEXT, PRIMARY KEY(source_id, actor_id))')
    db.execute('CREATE TABLE service_events (source_id INTEGER NOT NULL REFERENCES sources(id), message_id TEXT NOT NULL, PRIMARY KEY(source_id, message_id), FOREIGN KEY(source_id, message_id) REFERENCES messages(source_id, message_id))')
    db.execute('CREATE TABLE coverage (source_id INTEGER PRIMARY KEY REFERENCES sources(id), start TEXT, end TEXT, source TEXT, complete INTEGER NOT NULL DEFAULT 0 CHECK(complete IN (0,1)))')
    db.execute('CREATE TABLE coverage_declarations (source_id INTEGER NOT NULL REFERENCES sources(id), fingerprint TEXT NOT NULL, start TEXT, end TEXT, source TEXT, complete INTEGER NOT NULL CHECK(complete IN (0,1)), PRIMARY KEY(source_id, fingerprint))')
    for source_id, message_id, raw_json in db.execute('SELECT source_id, message_id, raw_json FROM messages').fetchall():
        row = json.loads(raw_json)
        if not isinstance(row, dict):
            raise ValueError('Invalid stored message during migration')
        actor = row.get('from_id')
        if isinstance(actor, (str, int)) and not isinstance(actor, bool) and str(actor):
            name = row.get('from') if isinstance(row.get('from'), str) else None
            db.execute('INSERT OR IGNORE INTO participants VALUES (?,?,?)', (source_id, str(actor), name))
        if row.get('type') == 'service':
            db.execute('INSERT INTO service_events VALUES (?,?)', (source_id, message_id))
    db.execute('INSERT INTO coverage(source_id) SELECT id FROM sources')
    db.execute('PRAGMA user_version=2')


def _record_coverage(db, source_id, coverage):
    if coverage is None:
        return
    values = (coverage.start.isoformat() if coverage.start else None,
              coverage.end.isoformat() if coverage.end else None, coverage.source, int(coverage.complete))
    fingerprint = hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()
    db.execute('INSERT OR IGNORE INTO coverage_declarations VALUES (?,?,?,?,?,?)', (source_id, fingerprint, *values))


def import_source(path, db_path, chat_id, account_id=None, chat_id_override=None, timezone='Europe/Moscow', coverage=None):
    """Import one source/chat transactionally. Return False if already imported."""
    if coverage is not None and not isinstance(coverage, CoverageWindow):
        raise TypeError('coverage must be a CoverageWindow or None')
    if coverage is not None and coverage.complete and (coverage.start is None or coverage.end is None):
        raise ValueError('Complete coverage requires both boundaries')
    info = inspect_source(path, account_id, chat_id_override)
    messages = load_messages(path, chat_id, account_id, chat_id_override, timezone)
    # Refuse a source changed between inspection and normalization.
    if any(info['sha256'] not in message.source_refs for message in messages):
        raise ValueError('Source changed during import')
    with Path(path).open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    if digest != info['sha256']:
        raise ValueError('Source changed during import')
    with closing(sqlite3.connect(db_path)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            db.execute('BEGIN IMMEDIATE')
            _migrate(db)
            db.execute('CREATE TABLE IF NOT EXISTS coverage_declarations (source_id INTEGER NOT NULL REFERENCES sources(id), fingerprint TEXT NOT NULL, start TEXT, end TEXT, source TEXT, complete INTEGER NOT NULL CHECK(complete IN (0,1)), PRIMARY KEY(source_id, fingerprint))')
            cursor = db.execute('INSERT OR IGNORE INTO sources(sha256, account_id, chat_id) VALUES (?,?,?)', (info['sha256'], account_id or '', str(chat_id)))
            if not cursor.rowcount:
                source_id = db.execute('SELECT id FROM sources WHERE sha256=? AND account_id=? AND chat_id=?', (info['sha256'], account_id or '', str(chat_id))).fetchone()[0]
                _record_coverage(db, source_id, coverage)
                return False
            source_id = cursor.lastrowid
            db.execute('INSERT INTO coverage VALUES (?,?,?,?,?)', (source_id, coverage.start.isoformat() if coverage and coverage.start else None, coverage.end.isoformat() if coverage and coverage.end else None, coverage.source if coverage else None, int(coverage.complete) if coverage else 0))
            _record_coverage(db, source_id, coverage)
            for message in messages:
                message_id = str(message.key.message_id)
                raw = json.dumps(message.metadata['telegram_raw'], ensure_ascii=False, allow_nan=False, sort_keys=True)
                db.execute('INSERT INTO messages VALUES (?,?,?,?,?)', (source_id, message_id, message.actor_id, message.timestamp.isoformat() if message.timestamp else None, raw))
                if message.actor_id:
                    db.execute('INSERT OR IGNORE INTO participants VALUES (?,?,?)', (source_id, message.actor_id, message.actor_name))
                if message.service:
                    db.execute('INSERT INTO service_events VALUES (?,?)', (source_id, message_id))
                for index, reaction in enumerate(message.reactions):
                    db.execute('INSERT INTO reactions VALUES (?,?,?,?,?,?,?)', (source_id, message_id, index, reaction.emoji, reaction.snapshot_count, reaction.actor_id, reaction.occurred_at.isoformat() if reaction.occurred_at else None))
                if message.media_path or message.media_type:
                    db.execute('INSERT INTO attachments VALUES (?,?,?,?,?,?,?)', (source_id, message_id, message.media_path, message.media_type, message.media_mime_type, message.duration_seconds, message.media_size_bytes))
                if message.asr_status is not None:
                    db.execute('INSERT INTO asr VALUES (?,?,?,?,?,?,?,?)', (source_id, message_id, message.asr_status, message.asr_engine, message.asr_model, message.asr_media_sha256, message.asr_result_job_id, message.spoken_text))
    return True
