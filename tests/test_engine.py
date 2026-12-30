import unittest
from pathlib import Path
from unittest.mock import patch

from telegram_wrapped.engine import Engine, MediaError, FatalEngineError


class EngineTests(unittest.TestCase):
    def test_no_audio_does_not_load_model(self):
        engine = Engine(Path('model'), 'ru', 'float16', 3)
        with patch('telegram_wrapped.engine.decode_audio', return_value=None):
            result = engine.transcribe(Path('synthetic.mp4'))
        self.assertEqual(result['status'], 'no_audio')
        self.assertEqual(result['text'], '')

    def test_decode_error_has_safe_code(self):
        from telegram_wrapped.decode import DecodeError
        engine = Engine(Path('model'), 'ru', 'float16', 3)
        with patch('telegram_wrapped.engine.decode_audio', side_effect=DecodeError('decode_timeout')):
            with self.assertRaises(MediaError) as exc:
                engine.transcribe(Path('private-name'))
        self.assertEqual(exc.exception.code, 'decode_timeout')
        self.assertNotIn('private-name', str(exc.exception))

    def test_cuda_failure_is_fatal_not_cpu_fallback(self):
        engine = Engine(Path('model'), 'ru', 'float16', 3)
        with patch('telegram_wrapped.engine.decode_audio', return_value=[0.1]), patch.object(engine, '_load_model', side_effect=RuntimeError('CUDA driver unavailable')):
            with self.assertRaises(FatalEngineError):
                engine.transcribe(Path('synthetic.wav'))

if __name__ == '__main__':
    unittest.main()

class DecoderTests(unittest.TestCase):
    def test_wav_decodes_and_playlist_is_rejected(self):
        import tempfile
        import wave
        from telegram_wrapped.decode import decode_audio, DecodeError
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.wav'
            with wave.open(str(path), 'wb') as w:
                w.setparams((1, 2, 16000, 1600, 'NONE', 'not compressed'))
                w.writeframes(b'\x00\x00' * 1600)
            self.assertEqual(len(decode_audio(path, 20)), 1600)
            path.write_text('#EXTM3U\nhttp://127.0.0.1:1/secret\n', encoding='utf-8')
            with self.assertRaises(DecodeError):
                decode_audio(path, 20)

    def test_oom_fallback_once_and_preserves_requested_compute(self):
        from types import SimpleNamespace
        class FakeModel:
            def transcribe(self, audio, **kwargs):
                self.options = kwargs
                return iter([]), SimpleNamespace(language='ru', language_probability=0.99)
        engine = Engine(Path('model'), 'ru', 'float16', 3)
        model = FakeModel()
        with patch('telegram_wrapped.engine.decode_audio', return_value=[0.0] * 160), patch.object(engine, '_load_model', side_effect=[RuntimeError('CUDA out of memory'), model]) as load:
            result = engine.transcribe(Path('synthetic.wav'))
        self.assertEqual([call.args[0] for call in load.call_args_list], ['float16', 'int8_float16'])
        self.assertEqual(engine.compute_type, 'float16')
        self.assertEqual(result['effective_compute_type'], 'int8_float16')
        self.assertEqual(result['status'], 'no_speech')
        self.assertEqual(model.options['task'], 'transcribe')
        self.assertTrue(model.options['vad_filter'])
        self.assertEqual(model.options['hallucination_silence_threshold'], 2.0)

class DecodeTimeoutTests(unittest.TestCase):
    def test_timeout_is_reported_without_path(self):
        import subprocess
        from telegram_wrapped.decode import decode_audio, DecodeError
        with patch('telegram_wrapped.decode.subprocess.run', side_effect=subprocess.TimeoutExpired('private', 1)):
            with self.assertRaises(DecodeError) as exc:
                decode_audio(Path('private-name'), 1)
        self.assertEqual(exc.exception.code, 'decode_timeout')
        self.assertNotIn('private', str(exc.exception))

class DecoderBoundaryTests(unittest.TestCase):
    def test_playlist_does_not_connect_to_listening_server(self):
        import socket
        import tempfile
        from telegram_wrapped.decode import decode_audio, DecodeError
        with socket.socket() as server, tempfile.TemporaryDirectory() as directory:
            server.bind(('127.0.0.1', 0))
            server.listen()
            server.settimeout(0.3)
            path = Path(directory) / 'playlist.m3u8'
            path.write_text(f'#EXTM3U\nhttp://127.0.0.1:{server.getsockname()[1]}/media\n', encoding='utf-8')
            with self.assertRaises(DecodeError):
                decode_audio(path, 10)
            with self.assertRaises(socket.timeout):
                server.accept()

    def test_oversized_decoding_has_explicit_safe_error(self):
        from telegram_wrapped.decode import decode_audio, DecodeError
        with patch('telegram_wrapped.decode.subprocess.run') as run:
            run.return_value.returncode = 4
            with self.assertRaises(DecodeError) as exc:
                decode_audio(Path('synthetic.wav'), 1)
        self.assertEqual(exc.exception.code, 'decoded_audio_too_long')

    def test_worker_stops_before_writing_over_limit(self):
        import io
        import tempfile
        import wave
        from types import SimpleNamespace
        from telegram_wrapped import decode
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.wav'
            with wave.open(str(path), 'wb') as w:
                w.setparams((1, 2, 16000, 1600, 'NONE', 'not compressed'))
                w.writeframes(b'\x00\x00' * 1600)
            output = io.BytesIO()
            with patch.object(decode, 'MAX_DECODED_BYTES', 100), patch.object(decode.sys, 'stdout', SimpleNamespace(buffer=output)):
                result = decode._worker(str(path))
            self.assertEqual(result, 4)
            self.assertLessEqual(len(output.getvalue()), 100)

class ConfigurableLimitTests(unittest.TestCase):
    def test_engine_passes_configured_limit(self):
        engine = Engine(Path('model'), 'ru', 'float16', 3, max_audio_seconds=42)
        with patch('telegram_wrapped.engine.decode_audio', return_value=None) as decode:
            engine.transcribe(Path('synthetic.wav'))
        self.assertEqual(decode.call_args.kwargs['max_audio_seconds'], 42)

    def test_rejects_invalid_limits(self):
        for value in (0, -1, float('inf'), float('nan')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Engine(Path('model'), 'ru', 'float16', 3, max_audio_seconds=value)

    def test_custom_limit_is_enforced_by_subprocess(self):
        import tempfile
        import wave
        from telegram_wrapped.decode import decode_audio, DecodeError
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.wav'
            with wave.open(str(path), 'wb') as w:
                w.setparams((1, 2, 16000, 1600, 'NONE', 'not compressed'))
                w.writeframes(b'\x00\x00' * 1600)
            with self.assertRaises(DecodeError) as exc:
                decode_audio(path, 10, max_audio_seconds=0.05)
            self.assertEqual(exc.exception.code, 'decoded_audio_too_long')
            self.assertEqual(len(decode_audio(path, 10, max_audio_seconds=0.2)), 1600)
