"""Install the pinned public model snapshot into a local directory."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

REPOSITORY = 'Systran/faster-whisper-large-v3'
REVISION = 'edaa852ec7e145841d8ffdb056a99866b5f0a478'
MODEL_SHA256 = '69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1'
DIGESTS = {
    'model.bin': MODEL_SHA256,
    'config.json': 'a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9',
    'preprocessor_config.json': '7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711',
    'tokenizer.json': '6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca',
    'vocabulary.json': 'c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1',
}
FILES = tuple(DIGESTS)


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path, default=Path('models/large-v3'))
    args = parser.parse_args()
    destination = args.model_dir.resolve()
    for name, expected in DIGESTS.items():
        path = destination / name
        if path.exists() and (not path.is_file() or digest(path) != expected):
            print('model_digest_mismatch: existing model was not changed')
            return 1
    if all((destination / name).is_file() for name in FILES):
        print('model_already_installed')
        return 0
    from huggingface_hub import snapshot_download
    snapshot_download(repo_id=REPOSITORY, revision=REVISION, local_dir=str(destination), allow_patterns=list(FILES))
    if not all((destination / name).is_file() and digest(destination / name) == expected for name, expected in DIGESTS.items()):
        print('model_verification_failed')
        return 1
    print('model_installed_and_verified')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
