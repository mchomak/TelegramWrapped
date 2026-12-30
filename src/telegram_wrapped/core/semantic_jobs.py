"""Durable semantic revisions and the local, lease-fenced host worker."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta

from psycopg.types.json import Jsonb

STAGES = ('themes', 'events')
PUBLIC_PROFILE = ('id', 'sha256', 'revision', 'quant', 'runtime_version', 'runtime_sha256', 'context', 'max_tokens', 'gpu_layers', 'format')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def _public_profile(profile):
    result = {k: v for k, v in profile.items() if k in PUBLIC_PROFILE}
    result.update(temperature=0, reasoning=False)
    return result


def publish_readiness(repo, profiles):
    """Publish only public profile fields; paths and runtime secrets stay on the host."""
    models = {key: _public_profile(profile) for key, profile in profiles.get('models', {}).items()}
    snapshot = {'default': profiles.get('default'), 'overrides': profiles.get('overrides', {}), 'models': models}
    with repo._connect() as db:
        db.execute('INSERT INTO semantic_readiness(id,snapshot,updated_at) VALUES(true,%s,now()) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot,updated_at=now()', (Jsonb(snapshot),))


def readiness(repo):
    with repo._connect() as db:
        row = db.execute("SELECT snapshot, updated_at > now()-interval '90 seconds' AS fresh FROM semantic_readiness WHERE id=true").fetchone()
    if not row:
        return {'default': None, 'overrides': {}, 'models': {}, 'ready': False, 'reason': 'worker_offline'}
    data = row['snapshot']
    selected = [data.get('overrides', {}).get(s, data.get('default')) for s in STAGES]
    valid = all(m in data.get('models', {}) and data['models'][m].get('sha256') and data['models'][m].get('context', 0) >= 4096 for m in selected)
    reason = '' if row['fresh'] and valid else 'worker_offline' if not row['fresh'] else 'profile_unavailable'
    return {**data, 'ready': not bool(reason), 'reason': reason}


def enqueue(repo, run_id, assignments=None, stages=None, force=False, *, _request=None):
    from . import semantic
    ready = _request['readiness'] if _request else readiness(repo)
    if not ready['ready']:
        raise ValueError(ready['reason'])
    stages = list(STAGES if stages is None else stages)
    if not stages or len(set(stages)) != len(stages) or any(s not in STAGES for s in stages):
        raise ValueError('invalid_stages')
    assignments = assignments or {}
    if any(s not in STAGES for s in assignments):
        raise ValueError('invalid_assignments')
    resolved = {s: assignments.get(s, ready['overrides'].get(s, ready['default'])) for s in stages}
    if any(m not in ready['models'] for m in resolved.values()):
        raise ValueError('profile_unavailable')
    run = repo.get_run(run_id)
    if not run or not run.get('analysis_config'):
        raise ValueError('run_unavailable')
    config = dict(run['analysis_config'])
    selected_config = dict(config)
    start = datetime.fromisoformat(config['period_start'])
    if start.tzinfo is None:
        raise ValueError('invalid_period')
    config['period_start'] = max(start, datetime.fromisoformat('2025-12-01T00:00:00+03:00')).isoformat()
    end = datetime.fromisoformat(config['period_end'])
    now = datetime.fromisoformat(_request['requested_at']) if _request else datetime.now(timezone.utc)
    if end.tzinfo is None:
        raise ValueError('invalid_period')
    effective_end = min(end, now)
    with repo._connect() as db:
        observed = db.execute('SELECT max(timestamp) AS latest FROM messages WHERE source_id=%s AND timestamp >= %s AND timestamp < %s', (run['source_version_id'], config['period_start'], effective_end)).fetchone()['latest']
    if observed is not None:
        effective_end = min(effective_end, observed + timedelta(microseconds=1))
    config['period_end'] = effective_end.isoformat()
    if datetime.fromisoformat(config['period_start']) >= datetime.fromisoformat(config['period_end']):
        raise ValueError('empty_period')
    snapshot = {'source_id': run['source_version_id'], 'config': config, 'selected_config': selected_config, 'stages': stages,
                'assignments': resolved, 'profiles': {m: ready['models'][m] for m in set(resolved.values())},
                'versions': {s: (_request['versions'] if _request else semantic.VERSIONS)[s] for s in stages}, 'force': bool(force)}
    fingerprint = _digest({'run_id':run_id, **{k:v for k,v in snapshot.items() if k != 'config'}})
    with repo._connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (fingerprint,))
        active = db.execute("SELECT id FROM semantic_revisions WHERE fingerprint=%s AND status IN ('queued','running','pausing','paused')", (fingerprint,)).fetchone()
        if active:
            return active['id']
        ident = uuid.uuid4().hex
        db.execute("INSERT INTO semantic_revisions(id,run_id,status,snapshot,fingerprint) VALUES(%s,%s,'queued',%s,%s)", (ident,run_id,Jsonb(snapshot),fingerprint))
    return ident


def history(repo, run_id):
    with repo._connect() as db:
        ids = db.execute('SELECT id FROM semantic_revisions WHERE run_id=%s ORDER BY created_at DESC,id DESC', (run_id,)).fetchall()
    return [get(repo, row['id']) for row in ids]


def get(repo, revision_id):
    with repo._connect() as db:
        row = db.execute('SELECT * FROM semantic_revisions WHERE id=%s', (revision_id,)).fetchone()
        if not row:
            return None
        counts = db.execute("SELECT count(*) AS total,count(*) FILTER (WHERE status='completed') AS done,coalesce(sum(input_tokens),0) AS input_tokens,coalesce(sum(output_tokens),0) AS output_tokens FROM semantic_units WHERE revision_id=%s", (revision_id,)).fetchone()
        current = db.execute("SELECT stage FROM semantic_units WHERE revision_id=%s AND status <> 'completed' ORDER BY position LIMIT 1", (revision_id,)).fetchone()
    stage = current['stage'] if current else None
    elapsed = max(0, (datetime.now(timezone.utc)-row['created_at']).total_seconds())
    eta = elapsed / counts['done'] * (counts['total'] - counts['done']) if counts['done'] and counts['total'] else None
    return {'id':row['id'], 'run_id':row['run_id'], 'status':row['status'], **counts, 'stage':stage,
            'model':row['snapshot']['assignments'].get(stage), 'metrics':row['metrics'], 'error':row['error'],
            'eta_seconds':eta, 'elapsed_seconds':elapsed, 'snapshot':row['snapshot'],
            'created_at':row['created_at'].isoformat(), 'updated_at':row['updated_at'].isoformat()}


def control(repo, revision_id, action):
    transitions = {'pause': {'queued':'paused','running':'pausing'}, 'resume': {'paused':'queued'},
                   'retry': {'failed':'queued'}, 'cancel': {'queued':'cancelled','running':'cancelled','pausing':'cancelled','paused':'cancelled','failed':'cancelled'}}
    if action not in transitions:
        raise ValueError('invalid_action')
    with repo._connect() as db:
        row = db.execute('SELECT status FROM semantic_revisions WHERE id=%s FOR UPDATE', (revision_id,)).fetchone()
        if not row or row['status'] not in transitions[action]:
            raise ValueError('invalid_transition')
        status = transitions[action][row['status']]
        db.execute("UPDATE semantic_revisions SET status=%s,error=NULL,updated_at=now(),lease_token=CASE WHEN %s='cancelled' THEN NULL ELSE lease_token END,lease_until=CASE WHEN %s='cancelled' THEN NULL ELSE lease_until END WHERE id=%s", (status,status,status,revision_id))
        if action == 'retry':
            db.execute("UPDATE semantic_units SET status='pending',attempts=0,error=NULL WHERE revision_id=%s AND status='failed'", (revision_id,))
    return get(repo, revision_id)


def attach(repo, job_id, assignments=None):
    if assignments and any(s not in STAGES for s in assignments):
        raise ValueError('invalid_assignments')
    from . import semantic
    ready = readiness(repo)
    if not ready['ready']:
        raise ValueError(ready['reason'])
    request = {'assignments': assignments, 'readiness': ready, 'versions': dict(semantic.VERSIONS), 'requested_at': datetime.now(timezone.utc).isoformat()}
    with repo._connect() as db:
        db.execute('INSERT INTO semantic_attachments(job_id,assignments) VALUES(%s,%s) ON CONFLICT(job_id) DO NOTHING', (job_id, Jsonb(request)))
    return job_id


def _claim(repo, worker_id):
    with repo._connect() as db:
        db.execute("UPDATE semantic_revisions SET status=CASE WHEN status='pausing' THEN 'paused' ELSE 'queued' END,worker_id=NULL,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE status IN ('running','pausing') AND lease_until<=now()")
        return db.execute("""UPDATE semantic_revisions SET status='running',worker_id=%s,lease_token=%s,
          lease_until=now()+interval '2 minutes',updated_at=now() WHERE id=(SELECT id FROM semantic_revisions
          WHERE status='queued' ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""", (worker_id,secrets.token_hex(16))).fetchone()


def _owned(db, revision):
    row = db.execute("SELECT status FROM semantic_revisions WHERE id=%s AND worker_id=%s AND lease_token=%s AND lease_until>now() FOR UPDATE", (revision['id'],revision['worker_id'],revision['lease_token'])).fetchone()
    if not row or row['status'] not in ('running','pausing'):
        raise ValueError('lease_lost')
    return row['status']


def _heartbeat(repo, revision, stop, lost):
    while not stop.wait(20):
        try:
            with repo._connect() as db:
                row = db.execute("UPDATE semantic_revisions SET lease_until=now()+interval '2 minutes',updated_at=now() WHERE id=%s AND worker_id=%s AND lease_token=%s AND status IN ('running','pausing') AND lease_until>now() RETURNING id", (revision['id'],revision['worker_id'],revision['lease_token'])).fetchone()
            if not row:
                lost.set(); return
        except Exception:
            lost.set(); return


def process_revision(repo, revision, profiles, runtime):
    """Process one lease. Only committed, validated units are reused after interruption."""
    from . import semantic
    from .worker import _decode_config
    snapshot = revision['snapshot']
    config = _decode_config(snapshot['config'])
    messages = repo.load_messages(snapshot['source_id'])
    stop, lost = threading.Event(), threading.Event()
    thread = threading.Thread(target=_heartbeat, args=(repo,revision,stop,lost), daemon=True)
    thread.start()
    try:
        # Snapshot identity is checked against the host's current files/configuration.
        for ident, expected in snapshot['profiles'].items():
            profile = profiles.get('models', {}).get(ident)
            if not profile or _public_profile(profile) != expected:
                raise ValueError('profile_changed')
        for stage in snapshot['stages']:
            if semantic.VERSIONS[stage] != snapshot['versions'][stage]:
                raise ValueError('method_changed')
        def unit_key(stage, stage_position, unit):
            return _digest({'source_id':snapshot['source_id'], 'config':snapshot['config'], 'stage':stage,
                            'version':snapshot['versions'][stage], 'profile':snapshot['profiles'][snapshot['assignments'][stage]],
                            'unit':unit, 'position':stage_position})
        def check_preparation():
            if lost.is_set():
                raise ValueError('lease_lost')
            with repo._connect() as db:
                if _owned(db, revision) == 'pausing':
                    db.execute("UPDATE semantic_revisions SET status='paused',worker_id=NULL,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE id=%s", (revision['id'],))
                    return False
            return True
        with repo._connect() as db:
            _owned(db, revision)
            existing = db.execute('SELECT unit_key,stage,position,unit FROM semantic_units WHERE revision_id=%s ORDER BY position', (revision['id'],)).fetchall()
        units = []
        if existing:
            positions = {stage:0 for stage in snapshot['stages']}
            for index, row in enumerate(existing):
                stage = row['stage']
                if stage not in positions or row['position'] != index or row['unit_key'] != unit_key(stage,positions[stage],row['unit']):
                    raise ValueError('unit_plan_changed')
                positions[stage] += 1
        else:
            position = 0
            for stage in snapshot['stages']:
                if not check_preparation():
                    return
                profile = profiles['models'][snapshot['assignments'][stage]]
                last_check = [0.0]
                def count_check():
                    if time.monotonic() - last_check[0] < 1:
                        return True
                    last_check[0] = time.monotonic()
                    return check_preparation()
                def count(text):
                    if not count_check():
                        raise ValueError('preparation_paused')
                    value = runtime.count(profile,text)
                    if not count_check():
                        raise ValueError('preparation_paused')
                    return value
                try:
                    prepared = semantic.prepare(messages,config,stage,profile,count)
                except ValueError as exc:
                    if str(exc) == 'preparation_paused':
                        return
                    raise
                for stage_position, unit in enumerate(prepared):
                    units.append((unit_key(stage,stage_position,unit),stage,position,unit))
                    position += 1
        with repo._connect() as db:
            _owned(db, revision)
            for key,stage,position,unit in units:
                db.execute("INSERT INTO semantic_units(revision_id,unit_key,stage,position,unit) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", (revision['id'],key,stage,position,Jsonb(unit)))
                if not snapshot['force']:
                    db.execute("""UPDATE semantic_units u SET status='completed',result=old.result,input_tokens=old.input_tokens,
                        output_tokens=old.output_tokens,reused_from=old.revision_id,updated_at=now()
                        FROM LATERAL (SELECT revision_id,result,input_tokens,output_tokens FROM semantic_units
                        WHERE unit_key=%s AND revision_id<>%s AND status='completed' ORDER BY updated_at DESC LIMIT 1) old
                        WHERE u.revision_id=%s AND u.unit_key=%s AND u.status='pending'""", (key,revision['id'],revision['id'],key))
        refresh_units = max(5, (len(existing) if existing else len(units)) // 100)
        last_aggregate = time.monotonic()
        since_aggregate = 0
        while True:
            with repo._connect() as db:
                state = _owned(db, revision)
                if state == 'pausing':
                    db.execute("UPDATE semantic_revisions SET status='paused',worker_id=NULL,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE id=%s", (revision['id'],))
                    return
                row = db.execute("SELECT * FROM semantic_units WHERE revision_id=%s AND status='pending' ORDER BY position LIMIT 1 FOR UPDATE", (revision['id'],)).fetchone()
                if row:
                    db.execute("UPDATE semantic_units SET attempts=attempts+1,updated_at=now() WHERE revision_id=%s AND unit_key=%s", (revision['id'],row['unit_key']))
            if row is None:
                break
            profile = profiles['models'][snapshot['assignments'][row['stage']]]
            try:
                response = runtime(profile,semantic.retry_prompt(row['unit'], min(row['attempts'],2)),row['unit']['schema'])
                validated = semantic.validate(row['unit'],response['data'])
                with repo._connect() as db:
                    _owned(db, revision)
                    db.execute("UPDATE semantic_units SET status='completed',result=%s,input_tokens=%s,output_tokens=%s,error=NULL,updated_at=now() WHERE revision_id=%s AND unit_key=%s", (Jsonb(validated),response.get('input_tokens'),response.get('output_tokens'),revision['id'],row['unit_key']))
            except Exception:
                with repo._connect() as db:
                    _owned(db, revision)
                    db.execute("UPDATE semantic_units SET status=CASE WHEN attempts>=3 THEN 'failed' ELSE 'pending' END,error='unit_failed',updated_at=now() WHERE revision_id=%s AND unit_key=%s", (revision['id'],row['unit_key']))
            since_aggregate += 1
            if since_aggregate >= refresh_units and time.monotonic() - last_aggregate >= 10:
                _aggregate(repo, revision, messages, config, semantic)
                since_aggregate = 0
                last_aggregate = time.monotonic()
            if lost.is_set():
                raise ValueError('lease_lost')
        _aggregate(repo, revision, messages, config, semantic)
        with repo._connect() as db:
            state = _owned(db, revision)
            failed = db.execute("SELECT EXISTS(SELECT 1 FROM semantic_units WHERE revision_id=%s AND status='failed') AS failed", (revision['id'],)).fetchone()['failed']
            status = 'paused' if state == 'pausing' else 'failed' if failed else 'completed'
            db.execute("UPDATE semantic_revisions SET status=%s,error=CASE WHEN %s='failed' THEN 'unit_failed' ELSE NULL END,finished_at=CASE WHEN %s='completed' THEN now() ELSE NULL END,worker_id=NULL,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE id=%s", (status,status,status,revision['id']))
    except Exception as exc:
        code = str(exc) if str(exc) in ('profile_changed','method_changed','unit_failed','unit_plan_changed') else 'worker_failed'
        try:
            with repo._connect() as db:
                _owned(db, revision)
                db.execute("UPDATE semantic_revisions SET status='failed',error=%s,worker_id=NULL,lease_token=NULL,lease_until=NULL,updated_at=now() WHERE id=%s", (code,revision['id']))
        except Exception:
            pass
    finally:
        stop.set()
        thread.join()


def _aggregate(repo, revision, messages, config, semantic):
    with repo._connect() as db:
        _owned(db, revision)
        rows = db.execute('SELECT stage,unit,result,status FROM semantic_units WHERE revision_id=%s ORDER BY position', (revision['id'],)).fetchall()
        totals = {stage:sum(row['stage']==stage for row in rows) for stage in revision['snapshot']['stages']}
        metrics = semantic.aggregate(messages,config,[(r['unit'],r['result']) for r in rows if r['status']=='completed'],totals)
        db.execute('UPDATE semantic_revisions SET metrics=%s,updated_at=now() WHERE id=%s', (Jsonb(metrics),revision['id']))


def _attachments(repo):
    with repo._connect() as db:
        rows = db.execute("SELECT a.job_id,a.assignments,j.run_id FROM semantic_attachments a JOIN jobs j ON j.id=a.job_id WHERE a.revision_id IS NULL AND a.error IS NULL AND j.phase='completed' AND j.run_id IS NOT NULL").fetchall()
    for row in rows:
        try:
            ident = enqueue(repo,row['run_id'],row['assignments']['assignments'],_request=row['assignments'])
            with repo._connect() as db:
                db.execute('UPDATE semantic_attachments SET revision_id=%s WHERE job_id=%s AND revision_id IS NULL', (ident,row['job_id']))
        except ValueError as exc:
            if str(exc) not in ('worker_offline','profile_unavailable'):
                with repo._connect() as db:
                    db.execute("UPDATE semantic_attachments SET error='enqueue_failed' WHERE job_id=%s", (row['job_id'],))


def _available_profiles():
    from pathlib import Path
    from .semantic_runtime import load_profiles
    profiles = load_profiles()
    models = {name: profile for name,profile in profiles.get('models', {}).items()
              if profile.get('path') and profile.get('runtime')
              and Path(profile['path']).is_file() and Path(profile['runtime']).is_file()}
    return {**profiles, 'models':models}


def _publish_loop(repo, stop, lock):
    while not stop.wait(20):
        try:
            lock.execute('SELECT 1')
        except Exception:
            return
        try:
            publish_readiness(repo, _available_profiles())
        except Exception:
            pass


def main():
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from .postgres import Repository
    from .semantic_runtime import Runtime
    repo = Repository()
    if not repo.dsn:
        raise SystemExit('TW_DATABASE_URL is required')
    try:
        connection = conninfo_to_dict(repo.dsn)
    except Exception:
        raise SystemExit('invalid PostgreSQL connection configuration')
    if connection.get('host') not in ('127.0.0.1','localhost','::1') or connection.get('hostaddr') not in (None,'127.0.0.1','::1'):
        raise SystemExit('semantic worker requires loopback PostgreSQL')
    worker_id = uuid.uuid4().hex
    runtime = Runtime()
    try:
        while True:
            stop = threading.Event()
            heartbeat = None
            try:
                with repo._connect() as lock:
                    lock.autocommit = True
                    if not lock.execute('SELECT pg_try_advisory_lock(74212605) AS acquired').fetchone()['acquired']:
                        raise SystemExit('semantic worker already running')
                    heartbeat = threading.Thread(target=_publish_loop,args=(repo,stop,lock),daemon=True)
                    heartbeat.start()
                    try:
                        while True:
                            lock.execute('SELECT 1')
                            try:
                                profiles = _available_profiles()
                                publish_readiness(repo, profiles)
                                _attachments(repo)
                                revision = _claim(repo,worker_id)
                                if revision:
                                    process_revision(repo,revision,profiles,runtime)
                                else:
                                    runtime.close()
                                    stop.wait(2)
                            except (OSError,ValueError,TypeError):
                                runtime.close()
                                stop.wait(5)
                    finally:
                        stop.set()
                        heartbeat.join()
            except psycopg.Error:
                runtime.close()
                threading.Event().wait(5)
    except KeyboardInterrupt:
        pass
    except Exception:
        raise SystemExit('semantic worker unavailable')
    finally:
        runtime.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
