import json
import unittest
from unittest.mock import patch

from telegram_wrapped.core.semantic_runtime import Runtime, load_profiles


class RuntimeTests(unittest.TestCase):
    def test_registry_can_be_selected_from_environment(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            registry = Path(folder) / 'profiles.json'
            registry.write_text(json.dumps({'default': 'synthetic', 'models': {}}), encoding='utf-8')
            with patch.dict('os.environ', {'TW_SEMANTIC_PROFILES': str(registry)}):
                self.assertEqual(load_profiles()['default'], 'synthetic')

    def test_missing_registry_is_not_ready(self):
        with patch('telegram_wrapped.core.semantic_runtime.REGISTRY') as registry:
            registry.exists.return_value = False
            self.assertEqual(load_profiles(), {'default': '', 'overrides': {}, 'models': {}})

    def test_structured_completion_and_token_count(self):
        profile = {'id': 'test', 'path': 'x.gguf', 'runtime': 'server', 'context': 4096, 'max_tokens': 128}
        runtime = Runtime()
        with patch.object(runtime, '_ensure_server'), patch.object(runtime, '_post', side_effect=[
            {'tokens': [1, 2, 3]},
            {'choices': [{'message': {'content': '{"items": []}'}}], 'usage': {'prompt_tokens': 3, 'completion_tokens': 4}},
        ]) as post:
            self.assertEqual(runtime.count(profile, 'тест'), 3)
            result = runtime(profile, 'тест', {'type': 'object'})
        self.assertEqual(result['data'], {'items': []})
        self.assertEqual((result['input_tokens'], result['output_tokens']), (3, 4))
        self.assertEqual(post.call_args.args[0], '/v1/chat/completions')
        self.assertFalse(post.call_args.args[1]['cache_prompt'])
        self.assertEqual(post.call_args.args[1]['response_format']['json_schema']['schema'], {'type': 'object'})

    def test_invalid_json_is_rejected(self):
        runtime = Runtime()
        profile = {'id': 'test'}
        with patch.object(runtime, '_ensure_server'), patch.object(runtime, '_post', return_value={'choices': [{'message': {'content': 'not json'}}], 'usage': {}}):
            with self.assertRaises(ValueError):
                runtime(profile, 'тест', {'type': 'object'})

    def test_model_digest_mismatch_is_rejected(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / 'test.gguf'
            model.write_bytes(b'synthetic')
            executable = Path(folder) / 'server.exe'
            executable.write_bytes(b'exe')
            runtime = Runtime()
            with self.assertRaisesRegex(ValueError, 'digest'):
                import hashlib
                runtime._ensure_server({'id': 'x', 'path': str(model), 'runtime': str(executable), 'sha256': '0' * 64,
                                        'runtime_sha256': hashlib.sha256(b'exe').hexdigest()})

    @unittest.skipUnless(__import__('sys').platform == 'win32', 'Windows job objects')
    def test_job_close_terminates_child(self):
        import subprocess
        import sys
        from telegram_wrapped.core.semantic_runtime import _Job
        job = _Job()
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        try:
            job.assign(child)
            job.close()
            child.wait(timeout=10)
            self.assertIsNotNone(child.returncode)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

    @unittest.skipUnless(__import__('sys').platform == 'win32', 'Windows job objects')
    def test_abrupt_worker_death_terminates_child(self):
        import ctypes
        import subprocess
        import sys
        program = ('import subprocess,sys,time; from telegram_wrapped.core.semantic_runtime import _Job; '
                   'job=_Job(); child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"], '
                   'stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); job.assign(child); '
                   'print(child.pid,flush=True); time.sleep(60)')
        worker = subprocess.Popen([sys.executable, '-c', program], stdout=subprocess.PIPE, text=True)
        try:
            pid = int(worker.stdout.readline().strip())
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.restype = ctypes.c_void_p
            kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            child = kernel.OpenProcess(0x100000, False, pid)
            self.assertTrue(child)
            try:
                worker.kill()
                worker.wait(timeout=10)
                self.assertEqual(kernel.WaitForSingleObject(child, 10000), 0)
            finally:
                kernel.CloseHandle(child)
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait()
            worker.stdout.close()

    def test_runtime_binary_digest_mismatch_is_rejected(self):
        import hashlib
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / 'test.gguf'
            model.write_bytes(b'model')
            executable = Path(folder) / 'server.exe'
            executable.write_bytes(b'exe')
            with self.assertRaisesRegex(ValueError, 'runtime digest'):
                Runtime()._ensure_server({'id': 'x', 'path': str(model), 'runtime': str(executable),
                    'sha256': hashlib.sha256(b'model').hexdigest(), 'runtime_sha256': '0' * 64})
