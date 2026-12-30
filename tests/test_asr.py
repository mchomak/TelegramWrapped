import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from telegram_wrapped.store import Queue
from telegram_wrapped.engine import MediaError

class FakeEngine:
    signature = {'revision': 'test', 'language': 'ru'}
    def __init__(self): self.calls = 0; self.fail = False
    def transcribe(self, path):
        self.calls += 1
        if self.fail: raise MediaError('decode_error')
        return {'status': 'completed', 'text': 'synthetic', 'segments': []}

class QueueTests(unittest.TestCase):
    def test_resume_verifies_and_force_failure_preserves_result(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='hash', unavailable_reason=None, source={})
            engine = FakeEngine()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                result = next((root / 'output').glob('*.json')); original = result.read_bytes()
                q.run([item], engine); self.assertEqual(engine.calls, 1)
                engine.fail = True; q.run([item], engine, force=True)
                self.assertEqual(result.read_bytes(), original)
                engine.fail = False; q.run([item], engine)
                self.assertEqual(engine.calls, 2)
                result.write_text('broken')
                q.run([item], engine); self.assertEqual(engine.calls, 3)

    def test_error_retry_and_missing_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='hash', unavailable_reason=None, source={})
            engine = FakeEngine()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine); self.assertEqual(engine.calls, 0)
                self.assertEqual(q.summary()['missing_media'], 1)
                media.write_bytes(b'a'); engine.fail = True
                q.run([item], engine); self.assertEqual(engine.calls, 1)
                engine.fail = False; q.run([item], engine); self.assertEqual(engine.calls, 1)
                q.run([item], engine, retry_errors=True); self.assertEqual(engine.calls, 2)

    def test_single_writer_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with Queue(root / 'state', root / 'output'):
                with self.assertRaisesRegex(RuntimeError, 'queue_locked'):
                    Queue(root / 'state', root / 'output')
    def test_failed_atomic_write_stops_and_keeps_previous_result(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='hash', unavailable_reason=None, source={})
            engine = FakeEngine()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                with patch('telegram_wrapped.store.os.replace', side_effect=OSError('disk error')):
                    with self.assertRaises(OSError): q.run([item], engine, force=True)
                q.run([item], engine)
                self.assertEqual(engine.calls, 2)
    def test_recovers_saved_result_after_index_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='hash', unavailable_reason=None, source={})
            engine = FakeEngine()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                q.db.execute("UPDATE jobs SET status='processing', result_hash=NULL")
                q.db.commit()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                self.assertEqual(engine.calls, 1)
                self.assertEqual(q.summary()['completed'], 1)
    def test_offline_guard_blocks_python_sockets(self):
        import os, subprocess, sys
        env = dict(os.environ)
        env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
        code = "import sys,socket; from telegram_wrapped.__main__ import _offline; sys.addaudithook(_offline); socket.socket()"
        result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('offline_network_blocked', result.stderr)
    def test_output_is_rejected_inside_export_root(self):
        from telegram_wrapped.__main__ import _separate
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / 'result.json').write_text('{}')
            with self.assertRaises(ValueError):
                _separate(root, root / 'data_local', root / 'output')
    def test_unexpected_engine_failure_stops_run(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='hash', unavailable_reason=None, source={})
            class Broken(FakeEngine):
                def transcribe(self, path): raise OSError('system failure')
            with Queue(root / 'state', root / 'output') as q:
                with self.assertRaises(OSError): q.run([item], Broken())
    def test_retry_changed_bytes_and_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='a', unavailable_reason=None, source={'sender_id': '1'})
            engine = FakeEngine(); engine.fail = True
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                item.sha256 = 'b'; media.write_bytes(b'b'); engine.fail = False
                q.run([item], engine, retry_errors=True)
                self.assertEqual(engine.calls, 2)
                item.source['sender_id'] = '2'
                q.run([item], engine)
                self.assertEqual(engine.calls, 3)
                self.assertEqual(len(list((root / 'output').glob('*.json'))), 2)
    def test_argument_errors_hide_value(self):
        import os, subprocess, sys
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
        for args in (['run', '--limit', 'PRIVATE_VALUE'], ['PRIVATE_VALUE']):
            result = subprocess.run([sys.executable, '-m', 'telegram_wrapped', *args], env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('PRIVATE_VALUE', result.stderr)
    def test_skipped_only_run_is_logged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=7, sha256='a', unavailable_reason=None, source={})
            engine = FakeEngine()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                q.run([item], engine)
                self.assertIn('skipped=1', (root / 'state' / 'run.log').read_text())
    def test_keyboard_interrupt_resumes_second_record(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            def item(key):
                return SimpleNamespace(key=key, chat_key='c', message_id=key, path=media,
                    date=None, duration_seconds=1, sha256='a', unavailable_reason=None, source={})
            class Interrupting(FakeEngine):
                def transcribe(self, path):
                    self.calls += 1
                    if self.calls == 2: raise KeyboardInterrupt()
                    return {'status': 'completed', 'text': 'synthetic', 'segments': []}
            engine = Interrupting()
            with self.assertRaises(KeyboardInterrupt):
                with Queue(root / 'state', root / 'output') as q: q.run([item('a'), item('b')], engine)
            with Queue(root / 'state', root / 'output') as q:
                q.run([item('a'), item('b')], engine)
                self.assertEqual(engine.calls, 3)
                self.assertEqual(q.summary()['completed'], 2)
    def test_duration_fallback_and_result_metadata(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=99, sha256='a', unavailable_reason=None, source={})
            class Fallback(FakeEngine):
                signature = {'requested_compute_type': 'float16'}
                def transcribe(self, path):
                    return {'status':'completed', 'decoded_duration_seconds': 3, 'effective_compute_type': 'int8_float16'}
            with Queue(root / 'state', root / 'output') as q:
                counts = q.run([item], Fallback())
                self.assertEqual(counts['fallbacks'], 1)
                log = (root / 'state' / 'run.log').read_text()
                self.assertIn('media_seconds=3.0', log)
                self.assertIn('eta_seconds=unknown', log)
                result = json.loads(next((root / 'output').glob('*.json')).read_text(encoding='utf-8'))
                self.assertIn('completed_at', result)
                self.assertEqual(result['model_name'], 'Systran/faster-whisper-large-v3')
    def test_summary_unique_recording_and_root_independent_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='a', unavailable_reason=None, source={'export_path':'first/result.json','source_id':'s'})
            engine = FakeEngine()
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], engine)
                item.source['export_path'] = 'second/result.json'
                q.run([item], engine); self.assertEqual(engine.calls, 1)
                item.sha256 = 'b'; q.run([item], engine)
                self.assertEqual(q.summary()['completed'], 2)
                self.assertEqual(q.summary()['transcribed'], 1)
    def test_summary_does_not_create_directories_or_modify_export(self):
        import os, subprocess, sys
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); export = root / 'export'; export.mkdir()
            (export / 'result.json').write_text('{}')
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
            result = subprocess.run([sys.executable, '-m', 'telegram_wrapped', 'summary', '--state', str(export), '--output', str(root / 'absent')], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(sorted(p.name for p in export.iterdir()), ['result.json'])
            self.assertFalse((root / 'absent').exists())
    def test_summary_rejects_unc_paths(self):
        import os, subprocess, sys
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
        result = subprocess.run([sys.executable, '-m', 'telegram_wrapped', 'summary', '--state', r'\\server\share'], env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('nonlocal_path', result.stderr)
    def test_readonly_summary_validates_existing_result(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); media = root / 'audio'; media.write_bytes(b'a')
            item = SimpleNamespace(key='k', chat_key='c', message_id=1, path=media,
                date=None, duration_seconds=1, sha256='a', unavailable_reason=None, source={})
            with Queue(root / 'state', root / 'output') as q:
                q.run([item], FakeEngine())
            self.assertEqual(Queue.read_summary(root / 'state', root / 'output')['transcribed'], 1)
            next((root / 'output').glob('*.json')).write_text('{}')
            self.assertEqual(Queue.read_summary(root / 'state', root / 'output')['invalid_result'], 1)
