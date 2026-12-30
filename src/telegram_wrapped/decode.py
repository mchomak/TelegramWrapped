"""Isolated, bounded-time decoding of local media with no external protocols."""
from __future__ import annotations

import math
import subprocess
import sys
import tempfile
from pathlib import Path

# Deliberately exclude playlist, manifest, image sequence and concat demuxers.
# Default: two hours of mono 16 kHz float32 audio.
DEFAULT_MAX_AUDIO_SECONDS = 7200
MAX_DECODED_BYTES = DEFAULT_MAX_AUDIO_SECONDS * 16000 * 4
_DEMUXERS = 'mov,matroska,webm,ogg,mp3,wav,flac,aac,amr,avi,mpeg,mp3,m4a'


class DecodeError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def decode_audio(path: Path, timeout: float, *, max_audio_seconds: float = DEFAULT_MAX_AUDIO_SECONDS):
    """Return mono 16 kHz float32 samples, or None when no audio track exists."""
    import numpy as np
    if not math.isfinite(max_audio_seconds) or max_audio_seconds <= 0:
        raise ValueError('invalid_audio_limit')
    max_bytes = (int(max_audio_seconds) * 16000 + int((max_audio_seconds % 1) * 16000)) * 4
    try:
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), str(path), str(max_bytes)],
                stdout=output, stderr=subprocess.DEVNULL, timeout=timeout,
                check=False,
            )
            if result.returncode == 3:
                return None
            if result.returncode == 4:
                raise DecodeError('decoded_audio_too_long')
            size = output.tell()
            if result.returncode != 0 or size % 4:
                raise DecodeError('decode_failed')
            if size > max_bytes:
                raise DecodeError('decoded_audio_too_long')
            output.seek(0)
            return np.fromfile(output, dtype='<f4', count=size // 4)
    except subprocess.TimeoutExpired:
        raise DecodeError('decode_timeout') from None
    except OSError:
        raise DecodeError('decoder_unavailable') from None



def _worker(path: str, max_bytes: int | None = None) -> int:
    import av
    import numpy as np
    # A Python file object prevents the top-level URL from being interpreted as
    # an FFmpeg protocol. protocol_whitelist also applies to nested opens.
    if max_bytes is None:
        max_bytes = MAX_DECODED_BYTES
    written = 0
    with open(path, 'rb') as stream:
        with av.open(stream, mode='r', options={
            'protocol_whitelist': 'pipe',
            'format_whitelist': _DEMUXERS,
            'enable_drefs': '0',
            'use_absolute_path': '0',
        }) as container:
            audio = next(iter(container.streams.audio), None)
            if audio is None:
                return 3
            resampler = av.AudioResampler(format='s16', layout='mono', rate=16000)
            for frame in container.decode(audio):
                for converted in resampler.resample(frame):
                    samples = converted.to_ndarray().reshape(-1).astype('<f4') / 32768.0
                    data = samples.tobytes()
                    written += len(data)
                    if written > max_bytes:
                        return 4
                    sys.stdout.buffer.write(data)
            for converted in resampler.resample(None):
                samples = converted.to_ndarray().reshape(-1).astype('<f4') / 32768.0
                data = samples.tobytes()
                written += len(data)
                if written > max_bytes:
                    return 4
                sys.stdout.buffer.write(data)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(_worker(sys.argv[1], int(sys.argv[2])))
    except Exception:
        sys.exit(2)
