"""Offline Faster Whisper engine with explicit CUDA failure semantics."""
from __future__ import annotations

import hashlib
import importlib.metadata
import math
import os
import sys
import time
from pathlib import Path

from .decode import DecodeError, decode_audio

REVISION = 'edaa852ec7e145841d8ffdb056a99866b5f0a478'
MODEL_SHA256 = '69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1'
MODEL_DIGESTS = {
    'model.bin': MODEL_SHA256,
    'config.json': 'a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9',
    'preprocessor_config.json': '7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711',
    'tokenizer.json': '6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca',
    'vocabulary.json': 'c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1',
}
MODEL_FILES = tuple(MODEL_DIGESTS)
_DLL_HANDLES = []


class FatalEngineError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class MediaError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _is_oom(exc: Exception) -> bool:
    message = str(exc).lower()
    return ('cuda' in message and 'out of memory' in message) or 'cuda_error_out_of_memory' in message


class Engine:
    def __init__(self, model_dir: Path, language: str = 'ru', compute_type: str = 'float16', decode_timeout: float = 300, *, max_audio_seconds: float = 7200):
        if compute_type not in ('float16', 'int8_float16') or not math.isfinite(decode_timeout) or decode_timeout <= 0 or not math.isfinite(max_audio_seconds) or max_audio_seconds <= 0:
            raise ValueError('invalid_engine_configuration')
        self.model_dir = Path(model_dir).resolve()
        self.language = language
        self.compute_type = compute_type
        self._effective_compute_type = compute_type
        self.decode_timeout = decode_timeout
        self.max_audio_seconds = max_audio_seconds
        self._model = None
        self._signature = None

    @property
    def signature(self) -> dict:
        if self._signature is None:
            try:
                digests = {name: _digest(self.model_dir / name) for name in MODEL_FILES}
                if digests != MODEL_DIGESTS:
                    raise FatalEngineError('model_digest_mismatch')
                version = importlib.metadata.version('faster-whisper')
                ct2_version = importlib.metadata.version('ctranslate2')
                av_version = importlib.metadata.version('av')
            except FatalEngineError:
                raise
            except OSError:
                raise FatalEngineError('model_missing') from None
            except importlib.metadata.PackageNotFoundError:
                raise FatalEngineError('engine_unavailable') from None
            self._signature = {'engine': 'faster-whisper', 'engine_version': version,
                'model_revision': REVISION, 'model_files_sha256': digests,
                'ctranslate2_version': ct2_version, 'av_version': av_version,
                'device': 'cuda', 'requested_compute_type': self.compute_type,
                'language': self.language, 'task': 'transcribe', 'beam_size': 5,
                'vad_filter': True, 'word_timestamps': True, 'hallucination_silence_threshold': 2.0, 'decode_timeout': self.decode_timeout, 'max_audio_seconds': self.max_audio_seconds}
        return self._signature.copy()

    def _load_model(self, compute_type: str):
        self.signature  # Verify model contents before loading native code.
        if os.name == 'nt':
            for component in ('cublas', 'cudnn'):
                directory = Path(sys.prefix) / 'Lib' / 'site-packages' / 'nvidia' / component / 'bin'
                if directory.is_dir() and str(directory) not in os.environ.get('PATH', '').split(os.pathsep):
                    _DLL_HANDLES.append(os.add_dll_directory(str(directory)))
                    os.environ['PATH'] = str(directory) + os.pathsep + os.environ.get('PATH', '')
        import ctranslate2
        if ctranslate2.get_cuda_device_count() < 1:
            raise FatalEngineError('cuda_unavailable')
        if compute_type not in ctranslate2.get_supported_compute_types('cuda'):
            raise FatalEngineError('cuda_compute_unsupported')
        from faster_whisper import WhisperModel
        return WhisperModel(str(self.model_dir), device='cuda', compute_type=compute_type, local_files_only=True)

    def transcribe(self, path: Path) -> dict:
        start = time.monotonic()
        try:
            audio = decode_audio(path, self.decode_timeout, max_audio_seconds=self.max_audio_seconds)
        except DecodeError as exc:
            raise MediaError(exc.code) from None
        if audio is None:
            return {'status': 'no_audio', 'text': '', 'segments': [], 'language': None,
                    'effective_compute_type': None, 'quality_flags': [],
                    'processing_seconds': time.monotonic() - start, 'decoded_duration_seconds': 0.0}
        duration = len(audio) / 16000
        effective = self._effective_compute_type
        while True:
            try:
                if self._model is None:
                    self._model = self._load_model(effective)
                segments, info = self._model.transcribe(audio, language=None if self.language == 'auto' else self.language,
                    task='transcribe', beam_size=5, vad_filter=True, word_timestamps=True, hallucination_silence_threshold=2.0)
                segments = list(segments)
                break
            except FatalEngineError:
                raise
            except Exception as exc:
                if effective == 'float16' and _is_oom(exc):
                    self._model = None
                    effective = 'int8_float16'
                    self._effective_compute_type = effective
                    continue
                raise FatalEngineError('cuda_oom' if _is_oom(exc) else 'engine_failure') from None
        converted = []
        flags = set()
        for segment in segments:
            no_speech = segment.no_speech_prob
            avg_logprob = segment.avg_logprob
            compression = segment.compression_ratio
            if no_speech > 0.6 or avg_logprob < -1 or compression > 2.4:
                flags.add('low_confidence')
            converted.append({'start': segment.start, 'end': segment.end, 'text': segment.text,
                'avg_logprob': avg_logprob, 'no_speech_prob': no_speech, 'compression_ratio': compression,
                'words': [{'start': w.start, 'end': w.end, 'word': w.word, 'probability': w.probability} for w in (segment.words or [])]})
        text = ''.join(item['text'] for item in converted)
        return {'status': 'completed' if text.strip() else 'no_speech', 'text': text,
            'segments': converted, 'language': info.language, 'language_probability': info.language_probability,
            'engine': 'faster-whisper', 'model_revision': REVISION, 'effective_compute_type': effective,
            'quality_flags': sorted(flags), 'processing_seconds': time.monotonic() - start,
            'decoded_duration_seconds': duration}
