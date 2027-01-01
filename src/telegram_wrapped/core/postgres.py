"""Private PostgreSQL snapshots and transactional job queue."""
from __future__ import annotations

import os
import re
import secrets
import hashlib
import json
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..analytics.models import ForwardKind, Message, MessageKey, Reaction
from .cache import plain_result

_ACTIVE = ('queued', 'running', 'importing', 'analyzing', 'saving')


def _json(value):
    return Jsonb(plain_result(value))


def _time(value):
    return datetime.fromisoformat(value) if value is not None else None


def _message(data):
    data = dict(data)
    data['key'] = MessageKey(**data['key'])
    if data['reply_to'] is not None:
        data['reply_to'] = MessageKey(**data['reply_to'])
    data['forward_kind'] = ForwardKind(data['forward_kind'])
    for name in ('timestamp', 'edited_at'):
        data[name] = _time(data[name])
    reactions = []
    for row in data['reactions']:
        row = dict(row)
        row['target_key'] = MessageKey(**row['target_key'])
        row['occurred_at'] = _time(row['occurred_at'])
        reactions.append(Reaction(**row))
    data['reactions'] = tuple(reactions)
    return Message(**data)


def validate_local_calendar_dsn(dsn):
    from .annual_import import require

    require(bool(dsn), 'database_url_required')
    options = conninfo_to_dict(dsn)
    require(not (options.get('service') or os.environ.get('PGSERVICE')), 'local_database_required')
    hosts = options.get('host', os.environ.get('PGHOST', '')).split(',')
    addresses = options.get('hostaddr', os.environ.get('PGHOSTADDR', '')).split(',')
    require(all(host in {'', 'localhost', '127.0.0.1', '::1'} or host.startswith('/') for host in hosts)
            and all(address in {'', '127.0.0.1', '::1'} for address in addresses), 'local_database_required')


class Repository:
    def __init__(self, dsn=None):
        self.dsn = dsn or os.environ.get('TW_DATABASE_URL')

    def _connect(self):
        if not self.dsn:
            raise ValueError('TW_DATABASE_URL is required')
        return psycopg.connect(self.dsn, row_factory=dict_row)

    def migrate(self):
        with self._connect() as db:
            db.execute('SELECT pg_advisory_xact_lock(74212601)')
            db.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())')
            for path in sorted((Path(__file__).parent / 'migrations').glob('[0-9][0-9][0-9]_*.sql')):
                version = path.name[:3]
                if not db.execute('SELECT 1 FROM schema_migrations WHERE version=%s', (version,)).fetchone():
                    db.execute(path.read_text(encoding='utf-8-sig'))
                    db.execute('INSERT INTO schema_migrations(version) VALUES (%s)', (version,))

    def save_import(self, *, account_namespace, chat_id, fingerprint, source, messages):
        with self._connect() as db:
            row = db.execute('INSERT INTO source_versions(account_namespace,chat_id,fingerprint,source) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id', (account_namespace, str(chat_id), fingerprint, _json(source))).fetchone()
            if row is None:
                return db.execute('SELECT id FROM source_versions WHERE account_namespace=%s AND chat_id=%s AND fingerprint=%s', (account_namespace, str(chat_id), fingerprint)).fetchone()['id']
            source_id = row['id']
            db.execute('INSERT INTO accounts VALUES (%s) ON CONFLICT DO NOTHING', (account_namespace,))
            db.execute('INSERT INTO chats VALUES (%s,%s) ON CONFLICT DO NOTHING', (account_namespace, str(chat_id)))
            for message in messages:
                if message.key.account_id != account_namespace or str(message.key.chat_id) != str(chat_id):
                    raise ValueError('message_scope_mismatch')
                mid = str(message.key.message_id)
                if message.actor_id:
                    db.execute('INSERT INTO participants VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (source_id, message.actor_id, message.actor_name))
                db.execute('INSERT INTO messages VALUES (%s,%s,%s,%s,%s,%s)', (source_id, mid, message.actor_id, message.timestamp, str(message.reply_to.message_id) if message.reply_to else None, _json(message)))
                for position, reaction in enumerate(message.reactions):
                    db.execute('INSERT INTO reactions VALUES (%s,%s,%s,%s,%s,%s,%s,%s)', (source_id, mid, position, reaction.emoji, reaction.snapshot_count, reaction.actor_id, reaction.occurred_at, _json(reaction)))
                if message.media_path or message.media_type:
                    db.execute('INSERT INTO media VALUES (%s,%s,%s,%s,%s)', (source_id, mid, message.media_type, message.media_path, _json(message)))
                if message.asr_status is not None:
                    db.execute('INSERT INTO asr VALUES (%s,%s,%s,%s)', (source_id, mid, message.asr_status, _json(message)))
            return source_id

    def find_import(self, account_namespace, chat_id, fingerprint):
        with self._connect() as db:
            row = db.execute('SELECT id FROM source_versions WHERE account_namespace=%s AND chat_id=%s AND fingerprint=%s', (account_namespace, str(chat_id), fingerprint)).fetchone()
            return row['id'] if row else None

    def get_message(self, source_version_id, message_id):
        with self._connect() as db:
            row = db.execute('SELECT payload FROM messages WHERE source_id=%s AND message_id=%s', (source_version_id, str(message_id))).fetchone()
            return _message(row['payload']) if row else None

    def get_media_messages(self, source_version_id, message_ids):
        with self._connect() as db:
            return db.execute("""SELECT message_id, payload->'source_refs' AS source_refs,
                COALESCE(payload #> '{metadata,telegram_raw}', jsonb_build_object(
                    'file', payload->'media_path', 'media_type', payload->'media_type'
                )) AS raw
                FROM messages WHERE source_id=%s AND message_id = ANY(%s)""",
                (source_version_id, list(message_ids))).fetchall()

    def get_import(self, source_version_id):
        with self._connect() as db:
            row = db.execute('SELECT source FROM source_versions WHERE id=%s', (source_version_id,)).fetchone()
            return row['source'] if row else None

    def load_messages(self, source_version_id):
        with self._connect() as db:
            rows = db.execute('SELECT payload FROM messages WHERE source_id=%s ORDER BY timestamp NULLS LAST, message_id', (source_version_id,)).fetchall()
            return [_message(row['payload']) for row in rows]

    def enqueue(self, fingerprint, payload, *, force=False):
        with self._connect() as db:
            db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (fingerprint,))
            active = db.execute('SELECT * FROM jobs WHERE fingerprint=%s AND phase = ANY(%s) ORDER BY created_at LIMIT 1', (fingerprint, list(_ACTIVE))).fetchone()
            if active:
                return active
            if not force:
                cached = db.execute("SELECT id FROM runs WHERE fingerprint=%s AND status='completed' ORDER BY created_at DESC LIMIT 1", (fingerprint,)).fetchone()
                if cached:
                    return {'id': None, 'phase': 'completed', 'run_id': cached['id'], 'cache_hit': True}
            return db.execute("INSERT INTO jobs(id,fingerprint,payload,phase) VALUES (%s,%s,%s,'queued') RETURNING *", (secrets.token_hex(16), fingerprint, _json(payload))).fetchone()

    def claim(self, worker_id, lease_seconds=300):
        if not worker_id or not 1 <= lease_seconds <= 86400:
            raise ValueError('invalid_lease')
        with self._connect() as db:
            return db.execute("""UPDATE jobs SET phase='running', worker_id=%s, lease_token=%s,
                lease_until=now()+(%s * interval '1 second'), updated_at=now()
                WHERE id=(SELECT id FROM jobs WHERE phase='queued' ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""", (worker_id, secrets.token_hex(16), lease_seconds)).fetchone()

    def update_job(self, job_id, worker_id, phase, progress, *, lease_token, error_code=None):
        if phase not in ('running','importing','analyzing','saving','failed') or not 0 <= progress <= 1:
            raise ValueError('invalid_job_state')
        if error_code is not None and not re.fullmatch(r'[a-z0-9_]{1,64}', error_code):
            raise ValueError('invalid_error_code')
        with self._connect() as db:
            row = db.execute("""UPDATE jobs SET phase=%s, progress=%s, error_code=%s, updated_at=now(), lease_until=now()+interval '5 minutes'
             WHERE id=%s AND worker_id=%s AND lease_token=%s AND lease_until>now() AND phase=ANY(%s) RETURNING *""", (phase, progress, error_code, job_id, worker_id, lease_token, list(_ACTIVE[1:]))).fetchone()
            if row is None:
                raise ValueError('lease_lost')
            return row

    def get_job(self, job_id):
        with self._connect() as db:
            return db.execute('SELECT * FROM jobs WHERE id=%s', (job_id,)).fetchone()

    def cancel_job(self, job_id):
        with self._connect() as db:
            return db.execute("UPDATE jobs SET phase='cancelled', lease_token=NULL, lease_until=NULL, updated_at=now() WHERE id=%s AND phase=ANY(%s) RETURNING *", (job_id, list(_ACTIVE))).fetchone()

    def retry_job(self, job_id):
        with self._connect() as db:
            row = db.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE', (job_id,)).fetchone()
            if row is None or row['phase'] not in ('failed','cancelled'):
                return None
        return self.enqueue(row['fingerprint'], row['payload'], force=True)

    def recover_jobs(self):
        with self._connect() as db:
            result = db.execute("UPDATE jobs SET phase='queued',worker_id=NULL,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE phase=ANY(%s) AND lease_until<=now()", (list(_ACTIVE[1:]),))
            return result.rowcount

    def complete(self, job_id, worker_id, source_version_id, run, features, *, lease_token):
        run = plain_result(run)
        run_id = run.get('run_id')
        if not isinstance(run_id, str) or not re.fullmatch(r'[0-9a-f]{32}', run_id):
            raise ValueError('invalid_run_id')
        metrics = run.get('metrics')
        if not isinstance(metrics, dict) or not metrics or not all(isinstance(v, dict) for v in metrics.values()):
            raise ValueError('invalid_metrics')
        status = 'error' if any(item.get('status') == 'error' for item in metrics.values()) else 'completed'
        with self._connect() as db:
            job = db.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE', (job_id,)).fetchone()
            if not job or job['worker_id'] != worker_id or job['lease_token'] != lease_token or job['phase'] not in _ACTIVE[1:] or job['lease_until'] is None or db.execute('SELECT %s > now() AS valid', (job['lease_until'],)).fetchone()['valid'] is not True:
                raise ValueError('lease_lost')
            source = db.execute('SELECT account_namespace,chat_id FROM source_versions WHERE id=%s', (source_version_id,)).fetchone()
            if not source or any(value is not None and str(value) != source[key] for key, value in (('chat_id', run.get('chat_id')), ('account_namespace', run.get('account_namespace')), ('chat_id', job['payload'].get('chat_id')), ('account_namespace', job['payload'].get('account_namespace')))):
                raise ValueError('source_scope_mismatch')
            db.execute('INSERT INTO runs(id,job_id,source_id,fingerprint,status,chat_id,title,period_start,period_end,payload,features) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)', (run_id,job_id,source_version_id,job['fingerprint'],status,str(run.get('chat_id','')),run.get('title'),run.get('period_start'),run.get('period_end'),_json({k: v for k, v in run.items() if k != 'metrics'}),_json(features)))
            for metric_id, metric in metrics.items():
                db.execute('INSERT INTO metric_results(run_id,metric_id,scope,status,payload) VALUES (%s,%s,%s,%s,%s)', (run_id,metric_id,_json(metric.get('scope',{})),metric.get('status'),_json(metric)))
            db.execute("UPDATE jobs SET phase=%s,progress=%s,run_id=%s,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE id=%s", ('completed' if status == 'completed' else 'failed', 1 if status == 'completed' else min(job['progress'], 0.99),run_id,job_id))
        return run_id

    def get_run(self, run_id):
        with self._connect() as db:
            row = db.execute('SELECT payload,source_id,status FROM runs WHERE id=%s', (run_id,)).fetchone()
            if row is None:
                return None
            payload = row['payload']
            if 'metrics' not in payload:
                metrics = db.execute("SELECT metric_id,payload FROM metric_results WHERE run_id=%s AND scope->>'kind' IS DISTINCT FROM 'saved_slice_v1'", (run_id,)).fetchall()
                payload = {**payload, 'metrics': {item['metric_id']: item['payload'] for item in metrics}}
            return {**payload, 'source_version_id': row['source_id'], 'run_status': row['status']}

    def import_calendar(self, run_id, bundle):
        from .annual_import import METHOD, calendar_metrics, prepare_calendar, require, validate_scope

        validate_local_calendar_dsn(self.dsn)
        revision_id = hashlib.sha256(f'{METHOD}:{run_id}:{bundle.fingerprint}'.encode()).hexdigest()[:32]
        with self._connect() as db:
            db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (f'annual-calendar:{run_id}',))
            scope = db.execute("""
                SELECT r.id, r.status, r.payload, r.source_id, r.chat_id, r.period_start, r.period_end,
                    s.chat_id AS source_chat_id, s.account_namespace, s.source
                FROM runs r JOIN source_versions s ON s.id=r.source_id WHERE r.id=%s
                """, (run_id,)).fetchone()
            require(scope is not None, 'run_not_found')
            validate_scope(bundle, scope)
            existing = db.execute('SELECT revision_id FROM annual_calendars WHERE run_id=%s AND bundle_sha256=%s',
                                  (run_id, bundle.fingerprint)).fetchone()
            if existing:
                return {'revision_id': existing['revision_id'], 'imported': False}
            rows = db.execute('SELECT payload FROM messages WHERE source_id=%s AND timestamp>=%s AND timestamp<%s',
                              (scope['source_id'], *bundle.period)).fetchall()
            calendar = prepare_calendar(bundle, scope, [_message(row['payload']) for row in rows], revision_id)
            metrics = db.execute("SELECT metric_id,payload FROM metric_results WHERE run_id=%s AND scope->>'kind' IS DISTINCT FROM 'saved_slice_v1'",
                                 (run_id,)).fetchall()
            overlay = calendar_metrics(calendar, {row['metric_id']: row['payload'] for row in metrics})
            model = bundle.plan.get('model')
            snapshot = {'kind': 'annual_calendar', 'stages': ['themes', 'events'],
                        'assignments': {'themes': model, 'events': model},
                        'versions': {'themes': METHOD, 'events': METHOD},
                        'bundle_sha256': bundle.fingerprint, 'source_sha256': bundle.source_sha256}
            db.execute("""
                INSERT INTO semantic_revisions(id,run_id,status,snapshot,fingerprint,metrics,finished_at)
                VALUES (%s,%s,'completed',%s,%s,%s,now())
                """, (revision_id, run_id, _json(snapshot), bundle.fingerprint, _json(overlay)))
            db.execute("""
                INSERT INTO annual_calendars(revision_id,run_id,source_id,bundle_sha256,source_sha256,calendar)
                VALUES (%s,%s,%s,%s,%s,%s)
                """, (revision_id, run_id, scope['source_id'], bundle.fingerprint, bundle.source_sha256,
                      _json(calendar)))
            with db.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO annual_calendar_artifacts(revision_id,name,sha256,contents) VALUES (%s,%s,%s,%s)
                    """, [(revision_id, name, calendar['artifacts'][name], contents)
                          for name, contents in sorted(bundle.artifacts.items())])
        return {'revision_id': revision_id, 'imported': True}

    def get_calendar(self, run_id, *, include_raw=False):
        with self._connect() as db:
            row = db.execute("""
                SELECT revision_id,calendar FROM annual_calendars WHERE run_id=%s ORDER BY imported_order DESC LIMIT 1
                """, (run_id,)).fetchone()
            if row is None:
                return None
            calendar = row['calendar']
            if include_raw:
                files = db.execute("""
                    SELECT name,contents FROM annual_calendar_artifacts
                    WHERE revision_id=%s AND name LIKE 'runs/%%.json'
                    ORDER BY name
                    """, (row['revision_id'],)).fetchall()
                calendar = {**calendar, 'raw_attempts': {file['name']: json.loads(file['contents']) for file in files}}
            return calendar

    def get_features(self, run_id):
        with self._connect() as db:
            row = db.execute('SELECT features FROM runs WHERE id=%s', (run_id,)).fetchone()
            return row['features'] if row else None

    def get_slice(self, run_id, author, month):
        with self._connect() as db:
            rows = db.execute("""SELECT metric_id,payload,scope FROM metric_results
                WHERE run_id=%s AND scope->>'kind'='saved_slice_v1'
                AND scope->'author' IS NOT DISTINCT FROM %s::jsonb
                AND scope->'month' IS NOT DISTINCT FROM %s::jsonb
                AND scope->>'version'=(SELECT max(scope->>'version') FROM metric_results
                    WHERE run_id=%s AND scope->>'kind'='saved_slice_v1'
                    AND scope->'author' IS NOT DISTINCT FROM %s::jsonb
                    AND scope->'month' IS NOT DISTINCT FROM %s::jsonb)""",
                (run_id, _json(author), _json(month), run_id, _json(author), _json(month))).fetchall()
        if not rows or len(rows) != rows[0]['scope'].get('count'):
            return None
        return {row['metric_id']: row['payload'] for row in rows}

    def save_slice(self, run_id, author, month, metrics):
        if not isinstance(metrics, dict) or not metrics or any(not isinstance(v, dict) or v.get('status') == 'error' for v in metrics.values()):
            raise ValueError('invalid_slice')
        from datetime import timezone
        scope = {'kind': 'saved_slice_v1', 'author': author, 'month': month,
                 'version': datetime.now(timezone.utc).isoformat(timespec='microseconds') + '-' + secrets.token_hex(8),
                 'count': len(metrics)}
        with self._connect() as db:
            for metric_id, metric in metrics.items():
                db.execute('INSERT INTO metric_results(run_id,metric_id,scope,status,payload) VALUES (%s,%s,%s,%s,%s)',
                           (run_id, metric_id, _json(scope), metric.get('status'), _json(metric)))

    def list_runs(self, limit=50, offset=0, query=None, status=None, period_start=None, period_end=None, sort='newest'):
        order = {'newest':'r.created_at DESC, r.id DESC','oldest':'r.created_at ASC, r.id ASC','title':'r.title ASC NULLS LAST, r.id ASC'}.get(sort)
        if order is None or not 1 <= limit <= 500 or offset < 0:
            raise ValueError('invalid_pagination')
        with self._connect() as db:
            return db.execute("""SELECT r.id,r.source_id,r.status,r.chat_id,r.title,r.period_start,r.period_end,r.created_at,
                s.fingerprint AS source_fingerprint,s.account_namespace,s.source->'participants' AS participants,
                s.source->'coverage' AS coverage,s.source->>'type' AS chat_type,r.payload->>'owner_id' AS owner_id,
                s.source->>'username' AS chat_username,
                r.payload->>'timezone' AS timezone,
                r.payload->'status_counts' AS status_counts,r.payload->'asr_coverage' AS asr_coverage,
                r.payload->>'generated_at' AS generated_at,r.payload->>'code_version' AS code_version,
                r.payload->>'registry_version' AS registry_version,
                (SELECT count(*) FROM messages m WHERE m.source_id=s.id) AS message_count,
                NOT EXISTS (SELECT 1 FROM runs newer JOIN source_versions ns ON ns.id=newer.source_id
                    WHERE ns.account_namespace=s.account_namespace AND ns.chat_id=s.chat_id
                    AND (newer.created_at,newer.id)>(r.created_at,r.id)) AS latest,
                EXISTS (SELECT 1 FROM source_versions newer WHERE newer.account_namespace=s.account_namespace
                    AND newer.chat_id=s.chat_id AND (newer.created_at,newer.id)>(s.created_at,s.id)) AS stale
                FROM runs r JOIN source_versions s ON s.id=r.source_id
                WHERE (%s::text IS NULL OR r.title ILIKE %s OR r.chat_id ILIKE %s)
                AND (%s::text IS NULL OR r.status=%s)
                AND (%s::timestamptz IS NULL OR r.period_end > %s)
                AND (%s::timestamptz IS NULL OR r.period_start < %s) ORDER BY """ + order + ' LIMIT %s OFFSET %s', (query, f'%{query}%', f'%{query}%', status,status,period_start,period_start,period_end,period_end,limit,offset)).fetchall()

    def save_comparison(self, snapshot):
        snapshot = plain_result(snapshot)
        comparison_id = snapshot.get('id') or secrets.token_hex(16)
        with self._connect() as db:
            db.execute('INSERT INTO comparisons(id,snapshot) VALUES (%s,%s)', (comparison_id,_json(snapshot)))
        return comparison_id

    def get_comparison(self, comparison_id):
        with self._connect() as db:
            row = db.execute('SELECT snapshot FROM comparisons WHERE id=%s', (comparison_id,)).fetchone()
            return row['snapshot'] if row else None

    def comparison_for_run(self, run_id):
        with self._connect() as db:
            row = db.execute("""
                SELECT snapshot FROM comparisons
                WHERE snapshot->>'status' IN ('computed', 'partial')
                  AND jsonb_array_length(snapshot->'cohort') >= 2
                  AND snapshot->'cohort' @> %s
                ORDER BY jsonb_array_length(snapshot->'cohort') DESC, created_at DESC, id DESC
                LIMIT 1
                """, (_json([{'run_id': run_id}]),)).fetchone()
            return row['snapshot'] if row else None

    def run_titles(self, run_ids):
        with self._connect() as db:
            rows = db.execute('SELECT id,title FROM runs WHERE id=ANY(%s) AND title IS NOT NULL', (run_ids,)).fetchall()
            return {row['id']: row['title'] for row in rows}

    def list_comparisons(self, limit=50, offset=0):
        if not 1 <= limit <= 500 or offset < 0:
            raise ValueError('invalid_pagination')
        with self._connect() as db:
            return db.execute('SELECT id,created_at FROM comparisons ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s', (limit,offset)).fetchall()


def main():
    Repository(os.environ.get('TW_MIGRATION_DATABASE_URL') or os.environ.get('TW_DATABASE_URL')).migrate()


if __name__ == '__main__':
    main()
