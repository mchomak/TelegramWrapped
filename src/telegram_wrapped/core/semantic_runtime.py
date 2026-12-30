"""Local, single-model llama.cpp runtime. No input or model output is logged."""
import hashlib
import ctypes
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / 'models' / 'semantic' / 'profiles.json'


class _Job:
    """A non-inheritable Windows job kills its children when the worker dies."""
    def __init__(self):
        from ctypes import wintypes
        class Basic(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                        ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                        ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]
        class Io(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ('ReadOperationCount', 'WriteOperationCount',
                'OtherOperationCount', 'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount')]
        class Extended(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', Basic), ('IoInfo', Io), ('ProcessMemoryLimit', ctypes.c_size_t),
                        ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t),
                        ('PeakJobMemoryUsed', ctypes.c_size_t)]
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self.kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def assign(self, child):
        if not self.kernel.AssignProcessToJobObject(self.handle, int(child._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def load_profiles():
    registry = Path(os.environ['TW_SEMANTIC_PROFILES']) if os.environ.get('TW_SEMANTIC_PROFILES') else REGISTRY
    if not registry.exists():
        return {'default': '', 'overrides': {}, 'models': {}}
    with registry.open(encoding='utf-8') as handle:
        profiles = json.load(handle)
    if not isinstance(profiles, dict) or not isinstance(profiles.get('models'), dict):
        raise ValueError('invalid semantic profile registry')
    profiles.setdefault('default', '')
    profiles.setdefault('overrides', {})
    return profiles


class Runtime:
    def __init__(self, timeout=180, startup_timeout=180):
        self.timeout = timeout
        self.startup_timeout = startup_timeout
        self._process = None
        self._job = None
        self._key = None
        self._port = None
        self._verified = {}
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def close(self):
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=10)
        self._process = None
        if self._job is not None:
            self._job.close()
            self._job = None
        self._key = None
        self._port = None

    def _post(self, endpoint, payload):
        request = urllib.request.Request(
            f'http://127.0.0.1:{self._port}{endpoint}',
            data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
            headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError('local semantic runtime request failed') from exc

    def _ensure_server(self, profile):
        key = json.dumps(profile, sort_keys=True)
        if self._key == key and self._process is not None and self._process.poll() is None:
            return
        self.close()
        executable = Path(profile['runtime'])
        model = Path(profile['path'])
        if not executable.is_file() or not model.is_file():
            raise RuntimeError('local semantic runtime or model is missing')
        expected_runtime = profile.get('runtime_sha256', '')
        with executable.open('rb') as handle:
            actual_runtime = hashlib.file_digest(handle, 'sha256').hexdigest()
        if not expected_runtime or actual_runtime != expected_runtime.lower():
            raise ValueError('semantic runtime digest mismatch')
        expected = profile.get('sha256', '')
        if not expected:
            raise ValueError('semantic model digest is required')
        stat = model.stat()
        fingerprint = (str(model.resolve()), stat.st_size, stat.st_mtime_ns, expected.lower())
        if fingerprint not in self._verified:
            digest = hashlib.sha256()
            with model.open('rb') as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                    digest.update(chunk)
            if digest.hexdigest() != expected.lower():
                raise ValueError('semantic model digest mismatch')
            self._verified[fingerprint] = True
        context = int(profile.get('context', 4096))
        if context < 4096:
            raise ValueError('semantic model context must be at least 4096')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            self._port = sock.getsockname()[1]
        args = [str(executable), '--model', str(model), '--host', '127.0.0.1', '--port', str(self._port),
                '--ctx-size', str(context), '--n-gpu-layers', str(profile.get('gpu_layers', 99)),
                '--parallel', '1', '--jinja', '--no-webui', '--no-context-shift', '--reasoning-budget', '0']
        self._job = _Job() if __import__('sys').platform == 'win32' else None
        try:
            self._process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if self._job:
                self._job.assign(self._process)
        except BaseException:
            self.close()
            raise
        self._key = key
        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                self.close()
                raise RuntimeError('local semantic runtime exited during startup')
            try:
                with self._opener.open(f'http://127.0.0.1:{self._port}/health', timeout=2) as response:
                    if response.status == 200:
                        return
            except (urllib.error.URLError, TimeoutError):
                pass
            time.sleep(.25)
        self.close()
        raise TimeoutError('local semantic runtime startup timed out')

    def count(self, profile, text):
        self._ensure_server(profile)
        return len(self._post('/tokenize', {'content': text, 'add_special': False})['tokens'])

    def __call__(self, profile, prompt, schema):
        self._ensure_server(profile)
        started = time.perf_counter()
        response = self._post('/v1/chat/completions', {
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0, 'max_tokens': int(profile.get('max_tokens', 1024)),
            'cache_prompt': False,
            'chat_template_kwargs': {'enable_thinking': False},
            'response_format': {'type': 'json_schema', 'json_schema': {'name': 'semantic', 'schema': schema}},
        })
        try:
            data = json.loads(response['choices'][0]['message']['content'])
            if not isinstance(data, dict):
                raise ValueError('semantic response must be an object')
            usage = response.get('usage', {})
            return {'data': data, 'input_tokens': int(usage.get('prompt_tokens', 0)),
                    'output_tokens': int(usage.get('completion_tokens', 0)),
                    'elapsed_seconds': time.perf_counter() - started,
                    'timings': response.get('timings', {})}
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError('invalid structured semantic response') from exc
