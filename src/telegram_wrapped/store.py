"""Persistent, single-writer transcription queue."""
from __future__ import annotations
import hashlib
from datetime import datetime, timezone
from contextlib import closing
import math
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time

SUCCESS = {'completed', 'no_audio', 'no_speech'}

def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

class Queue:
    def __init__(self, state_dir: Path, output_dir: Path):
        self.state_dir, self.output_dir = Path(state_dir), Path(output_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.lock = open(self.state_dir / 'queue.lock', 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                self.lock.seek(0); self.lock.write(b'0'); self.lock.flush(); self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise RuntimeError('queue_locked') from None
        try:
            self.db = sqlite3.connect(self.state_dir / 'progress.sqlite3')
            self.db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT NOT NULL, result_hash TEXT, duration REAL, error_code TEXT)')
            columns = {row[1] for row in self.db.execute('PRAGMA table_info(jobs)')}
            if 'retry_group' not in columns: self.db.execute('ALTER TABLE jobs ADD COLUMN retry_group TEXT')
            if 'record_key' not in columns: self.db.execute('ALTER TABLE jobs ADD COLUMN record_key TEXT')
            self.db.execute("UPDATE jobs SET status='missing_media' WHERE status='missing'")
            self.db.execute("UPDATE jobs SET status='interrupted' WHERE status='processing'")
            self.db.commit()
        except BaseException:
            self.lock.close()
            raise

    def __enter__(self): return self
    def __exit__(self, *args): self.close()
    def close(self):
        self.db.close()
        self.lock.close()

    def _valid(self, job_id, row):
        if not row or row[0] not in SUCCESS or not row[1]: return False
        if not all(isinstance(v, str) and len(v) == 64 and all(c in '0123456789abcdef' for c in v) for v in (job_id, row[1])): return False
        try:
            path = self.output_dir / (job_id + '.' + row[1] + '.json')
            if path.is_symlink() or path.resolve().parent != self.output_dir.resolve(): return False
            data = path.read_bytes()
            result = json.loads(data)
            return _hash(data) == row[1] and result.get('job_id') == job_id and result.get('status') == row[0]
        except (OSError, ValueError, TypeError, AttributeError): return False

    def _recover(self, job_id, duration, retry_group, record_key):
        for path in sorted(self.output_dir.glob(job_id + '.*.json')):
            parts = path.name.split('.')
            if len(parts) != 3: continue
            digest = parts[1]
            for status in SUCCESS:
                if self._valid(job_id, (status, digest)):
                    self.db.execute('INSERT OR REPLACE INTO jobs (id,status,result_hash,duration,error_code,retry_group,record_key) VALUES (?, ?, ?, ?, NULL, ?, ?)', (job_id, status, digest, duration, retry_group, record_key))
                    self.db.commit()
                    return (status, digest)
        return None

    def _save(self, job_id, result):
        data = _canonical(result)
        name = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.output_dir, prefix='.pending-', delete=False) as f:
                name = f.name
                f.write(data); f.flush(); os.fsync(f.fileno())
            os.replace(name, self.output_dir / (job_id + '.' + _hash(data) + '.json'))
        finally:
            if name and os.path.exists(name): os.unlink(name)
        return _hash(data)

    def run(self, items, engine, *, force=False, retry_errors=False, limit=None):
        started = time.monotonic(); counts = {'selected': len(items), 'processed': 0, 'skipped': 0, 'errors': 0, 'missing': 0, 'completed': 0, 'no_audio': 0, 'no_speech': 0, 'retained_errors': 0, 'fallbacks': 0}
        seconds = 0.0; useful_samples = 0
        for item in items:
            if limit is not None and counts['processed'] >= limit: break
            identity = {'key': item.key, 'source': {k: v for k, v in item.source.items() if k != 'export_path'}, 'sha256': item.sha256, 'engine': engine.signature}
            retry_group = _hash(_canonical({'key': item.key, 'engine': engine.signature}))
            job_id = _hash(_canonical(identity))
            row = self.db.execute('SELECT status,result_hash FROM jobs WHERE id=?', (job_id,)).fetchone()
            if row and row[0] == 'interrupted':
                row = self._recover(job_id, item.duration_seconds, retry_group, item.key) or row
            valid = self._valid(job_id, row)
            if valid and not force:
                counts['skipped'] += 1; counts[row[0]] += 1; continue
            if row and row[0] == 'error' and not (retry_errors or force):
                counts['skipped'] += 1; counts['retained_errors'] += 1; continue
            previous_error = self.db.execute("SELECT 1 FROM jobs WHERE retry_group=? AND status='error' LIMIT 1", (retry_group,)).fetchone()
            if retry_errors and not force and (not row or row[0] != 'error') and not previous_error:
                counts['skipped'] += 1; continue
            if item.path is None or item.unavailable_reason or not item.path.is_file():
                counts['missing'] += 1
                if not valid:
                    self.db.execute("INSERT OR REPLACE INTO jobs (id,status,result_hash,duration,error_code,retry_group,record_key) VALUES (?, 'missing_media', NULL, NULL, 'media_missing', ?, ?)", (job_id, retry_group, item.key)); self.db.commit()
                continue
            if not valid:
                self.db.execute("INSERT OR REPLACE INTO jobs (id,status,result_hash,duration,error_code,retry_group,record_key) VALUES (?, 'processing', NULL, NULL, NULL, ?, ?)", (job_id, retry_group, item.key)); self.db.commit()
            counts['processed'] += 1
            try:
                result = engine.transcribe(item.path)
                if result.get('status') not in SUCCESS: raise ValueError('invalid_status')
            except Exception as exc:
                from .engine import MediaError
                if not isinstance(exc, MediaError): raise
                counts['errors'] += 1
                if valid: counts['retained_errors'] += 1
                if not valid:
                    code = getattr(exc, 'code', 'processing_error')
                    if not isinstance(code, str) or not code.replace('_', '').isalnum() or len(code) > 64: code = 'processing_error'
                    self.db.execute("INSERT OR REPLACE INTO jobs (id,status,result_hash,duration,error_code,retry_group,record_key) VALUES (?, 'error', NULL, NULL, ?, ?, ?)", (job_id, code, retry_group, item.key)); self.db.commit()
            else:
                result = dict(result, schema_version=1, job_id=job_id, source=item.source, source_sha256=item.sha256, engine_signature=engine.signature, model_name='Systran/faster-whisper-large-v3', completed_at=datetime.now(timezone.utc).isoformat())
                result_hash = self._save(job_id, result)
                self.db.execute('INSERT OR REPLACE INTO jobs (id, status, result_hash, duration, error_code, retry_group, record_key) VALUES (?, ?, ?, ?, NULL, ?, ?)', (job_id, result['status'], result_hash, item.duration_seconds, retry_group, item.key)); self.db.commit()
                decoded = result.get('decoded_duration_seconds')
                seconds += decoded if isinstance(decoded, (int, float)) and not isinstance(decoded, bool) and math.isfinite(decoded) and decoded >= 0 else item.duration_seconds or 0
                effective = result.get('effective_compute_type')
                requested = engine.signature.get('requested_compute_type')
                if effective in ('float16', 'int8_float16') and requested in ('float16', 'int8_float16') and effective != requested: counts['fallbacks'] += 1
                counts[result['status']] += 1
                if result['status'] in ('completed', 'no_speech') and seconds > 0: useful_samples += 1
            elapsed = time.monotonic() - started
            remaining = max(0, counts['selected'] - counts['processed'] - counts['skipped'] - counts['missing'])
            eta = elapsed / counts['processed'] * remaining if useful_samples >= 2 and seconds > 0 else None
            percent = 100 * (counts['processed'] + counts['skipped'] + counts['missing']) / counts['selected'] if counts['selected'] else 100
            speed = seconds / elapsed if elapsed else 0
            line = 'processed={processed} skipped={skipped} errors={errors} retained_errors={retained_errors} fallback_int8_float16={fallbacks} missing={missing} completed={completed} no_audio={no_audio} no_speech={no_speech} selected={selected} percent={percent:.1f} media_seconds={seconds:.1f} elapsed_seconds={elapsed:.1f} realtime_factor={speed:.2f} eta_seconds={eta}'.format(**counts, percent=percent, seconds=seconds, elapsed=elapsed, speed=speed, eta=round(eta) if eta is not None else 'unknown')
            print(line, flush=True)
            with (self.state_dir / 'run.log').open('a', encoding='utf-8') as log: log.write(line + '\n')
        line = 'final processed={processed} skipped={skipped} errors={errors} retained_errors={retained_errors} fallback_int8_float16={fallbacks} missing={missing} completed={completed} no_audio={no_audio} no_speech={no_speech} selected={selected}'.format(**counts)
        print(line, flush=True)
        with (self.state_dir / 'run.log').open('a', encoding='utf-8') as log: log.write(line + '\n')
        return counts

    @classmethod
    def read_summary(cls, state_dir: Path, output_dir: Path):
        db_path = Path(state_dir) / 'progress.sqlite3'
        if not db_path.is_file(): return {'total': 0, 'transcribed': 0}
        queue = cls.__new__(cls)
        queue.output_dir = Path(output_dir)
        with closing(sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True)) as queue.db:
            return queue.summary()

    def summary(self):
        counts = {}; transcribed = set(); unidentified = 0
        columns = {row[1] for row in self.db.execute('PRAGMA table_info(jobs)')}
        key_column = 'record_key' if 'record_key' in columns else 'NULL'
        for job_id, status, digest, record_key in self.db.execute('SELECT id, status, result_hash, ' + key_column + ' FROM jobs'):
            if status in SUCCESS and not self._valid(job_id, (status, digest)):
                status = 'invalid_result'
            counts[status] = counts.get(status, 0) + 1
            if status == 'completed':
                if record_key is None: unidentified += 1
                else: transcribed.add(record_key)
        counts['total'] = sum(counts.values())
        counts['transcribed'] = len(transcribed)
        if unidentified: counts['transcribed_unidentified_versions'] = unidentified
        return counts
