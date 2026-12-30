"""Install pinned official llama.cpp runtime and register locally verified GGUFs."""
import argparse
import concurrent.futures
import hashlib
import json
import subprocess
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'models' / 'semantic'
VERSION = 'b13810'
ASSETS = {
    'llama': ('llama-b13810-bin-win-cuda-12.4-x64.zip', 393076277, 'a86ca76b4547d140fbd43d5410149126d15260302edc144d4f76548700269f32'),
    'cuda': ('cudart-llama-bin-win-cuda-12.4-x64.zip', 391443627, '8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6'),
}
URL = 'https://github.com/ggml-org/llama.cpp/releases/download/' + VERSION + '/'


def download_asset(name, size):
    cache = BASE / ('download-' + name)
    cache.mkdir(parents=True, exist_ok=True)
    chunk_size = 8 * 1024 * 1024
    def get(index):
        start = index * chunk_size
        end = min(start + chunk_size, size) - 1
        target = cache / str(index)
        if target.exists() and target.stat().st_size == end - start + 1:
            return target
        for attempt in range(6):
            result = subprocess.run(['curl.exe', '-sSL', '--fail', '--max-time', '90', '--range',
                                     f'{start}-{end}', '--output', str(target), URL + name],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if result.returncode == 0 and target.exists() and target.stat().st_size == end - start + 1:
                return target
            time.sleep(attempt + 1)
        raise RuntimeError('download failed for release asset range')
    count = (size + chunk_size - 1) // chunk_size
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        parts = list(pool.map(get, range(count)))
    archive = BASE / name
    with archive.open('wb') as output:
        for part in parts:
            with part.open('rb') as source:
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
    return archive


def install():
    target = BASE / ('llama.cpp-' + VERSION)
    target.mkdir(parents=True, exist_ok=True)
    for name, size, expected in ASSETS.values():
        archive = download_asset(name, size)
        with archive.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        if digest != expected:
            raise ValueError('release asset digest mismatch')
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                path = (target / item.filename).resolve()
                if not path.is_relative_to(target.resolve()):
                    raise ValueError('unsafe release archive path')
            z.extractall(target)
        print(name, digest, flush=True)
    license_path = target / 'LICENSE'
    result = subprocess.run(['curl.exe', '-sSL', '--fail', '--max-time', '60', '--output', str(license_path),
        'https://raw.githubusercontent.com/ggml-org/llama.cpp/2bbde6cd1/LICENSE'])
    if result.returncode or hashlib.sha256(license_path.read_bytes()).hexdigest() != '94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d':
        raise ValueError('runtime license download or digest verification failed')
    print('Installed official runtime in', target, flush=True)


def register(default='qwen3-4b'):
    server = BASE / ('llama.cpp-' + VERSION) / 'llama-server.exe'
    with server.open('rb') as handle:
        runtime_sha256 = hashlib.file_digest(handle, 'sha256').hexdigest()
    models = {}
    for size, quant in [('1.7B', 'Q8_0'), ('4B', 'Q4_K_M')]:
        folder = BASE / ('Qwen3-' + size + '-GGUF')
        meta_path = folder / 'info.json'
        if not meta_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding='utf-8-sig'))
        filename = f'Qwen3-{size}-{quant}.gguf'
        path = folder / filename
        entries = [item for item in meta['siblings'] if item.get('rfilename') == filename]
        if not path.is_file() or not entries or not entries[0].get('lfs', {}).get('sha256'):
            continue
        digest = hashlib.file_digest(path.open('rb'), 'sha256').hexdigest()
        if digest != entries[0]['lfs']['sha256']:
            raise ValueError(f'model digest mismatch: {filename}')
        model_id = 'qwen3-' + size.lower()
        models[model_id] = {'id': model_id, 'path': str(path), 'sha256': digest,
                            'revision': meta['sha'], 'quant': quant, 'runtime': str(server),
                            'runtime_version': VERSION, 'runtime_sha256': runtime_sha256, 'context': 4096, 'max_tokens': 1024,
                            'gpu_layers': 99, 'license': 'Apache-2.0'}
    if default not in models:
        raise ValueError('default model is not installed and verified')
    (BASE / 'profiles.json').write_text(json.dumps({'default': default, 'overrides': {}, 'models': models}, indent=2), encoding='utf-8')
    print('Registered:', ', '.join(models), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['install-runtime', 'register'])
    parser.add_argument('--default', default='qwen3-4b')
    args = parser.parse_args()
    if args.action == 'install-runtime':
        install()
    else:
        register(args.default)
