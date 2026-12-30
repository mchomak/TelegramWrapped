"""Offline command line for scanning and transcribing Telegram exports."""
from __future__ import annotations
import argparse
import json
import math
import os
from pathlib import Path, PureWindowsPath
import sys
from zoneinfo import ZoneInfo

for name in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'HF_DATASETS_OFFLINE', 'DO_NOT_TRACK'):
    os.environ[name] = '1'
os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'

def _offline(event, args):
    if event.startswith('socket.'):
        raise PermissionError('offline_network_blocked')

class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, 'invalid_arguments\n')

def _parser():
    p = SafeParser(prog='telegram_wrapped')
    sub = p.add_subparsers(dest='command', required=True)
    for command in ('scan', 'run'):
        q = sub.add_parser(command)
        q.add_argument('--root', type=Path, default=Path.cwd())
        q.add_argument('--since', default='2025-12-01T00:00:00')
        q.add_argument('--until')
        q.add_argument('--timezone', default='Europe/Moscow')
        q.add_argument('--export-timezone', default='Europe/Moscow')
        q.add_argument('--chat'); q.add_argument('--message')
        if command == 'run':
            q.add_argument('--model', type=Path, default=Path('models/large-v3'))
            q.add_argument('--state', type=Path, default=Path('data_local'))
            q.add_argument('--output', type=Path, default=Path('output'))
            q.add_argument('--language', default='ru', help='language code or auto')
            q.add_argument('--compute-type', choices=('float16', 'int8_float16'), default='float16')
            q.add_argument('--decode-timeout', type=float, default=300)
            q.add_argument('--max-audio-seconds', type=float, default=7200)
            q.add_argument('--limit', type=int)
            q.add_argument('--retry-errors', action='store_true')
            q.add_argument('--force', action='store_true')
    q = sub.add_parser('summary')
    q.add_argument('--state', type=Path, default=Path('data_local'))
    q.add_argument('--output', type=Path, default=Path('output'))
    return p

def _local(path):
    if PureWindowsPath(str(path)).drive.startswith('\\\\'):
        raise ValueError('nonlocal_path')
    resolved = path.resolve()
    if PureWindowsPath(str(resolved)).drive.startswith('\\\\'):
        raise ValueError('nonlocal_path')
    return resolved

def _separate(root, state, output):
    root, state, output = (p.resolve() for p in (root, state, output))
    if state == output or state in output.parents or output in state.parents:
        raise ValueError('state_output_overlap')
    # The scanner excludes these exact top-level names; other internal locations
    # could be export directories and are therefore refused.
    for path, allowed in ((state, root / 'data_local'), (output, root / 'output')):
        if any((parent / 'result.json').is_file() for parent in (path, *path.parents)):
            raise ValueError('output_overlaps_export')
        if path.exists():
            for directory, dirs, files in os.walk(path, followlinks=False):
                dirs[:] = [name for name in dirs if not (Path(directory) / name).is_symlink()]
                if 'result.json' in files: raise ValueError('output_overlaps_export')
        if path == root or root in path.parents:
            if path != allowed: raise ValueError('output_inside_scan_root')
        if path in root.parents: raise ValueError('output_contains_scan_root')

def main(argv=None):
    args = _parser().parse_args(argv)
    sys.addaudithook(_offline)
    try:
        from .store import Queue
        if args.command == 'summary':
            print(json.dumps(Queue.read_summary(_local(args.state), _local(args.output)), sort_keys=True))
            return 0
        _local(args.root)
        if args.command == 'run':
            _local(args.state); _local(args.output); _local(args.model)
        from .discovery import scan, parse_date
        zone, export_zone = ZoneInfo(args.timezone), ZoneInfo(args.export_timezone)
        since = parse_date(args.since, zone)
        until = parse_date(args.until, zone) if args.until else None
        if until is not None and until <= since: raise ValueError('invalid_period')
        if args.command == 'run':
            if args.limit is not None and args.limit < 1: raise ValueError('invalid_limit')
            if not math.isfinite(args.decode_timeout) or args.decode_timeout <= 0: raise ValueError('invalid_timeout')
            if not math.isfinite(args.max_audio_seconds) or args.max_audio_seconds <= 0: raise ValueError('invalid_audio_limit')
            _separate(args.root, args.state, args.output)
        items, report = scan(args.root, since, until, export_zone, zone)
        if args.chat is not None: items = [i for i in items if str(i.chat_key) == args.chat or str(i.source.get('chat_id')) == args.chat]
        if args.message is not None: items = [i for i in items if str(i.message_id) == args.message]
        items.sort(key=lambda i: i.date)
        print(json.dumps(report, ensure_ascii=False, sort_keys=True), flush=True)
        if args.command == 'scan': return 0
        from .engine import Engine
        engine = Engine(args.model, args.language, args.compute_type, args.decode_timeout, max_audio_seconds=args.max_audio_seconds)
        with Queue(args.state, args.output) as queue:
            result = queue.run(items, engine, force=args.force, retry_errors=args.retry_errors, limit=args.limit)
            print(json.dumps(result, sort_keys=True), flush=True)
        return 1 if result['errors'] else 0
    except KeyboardInterrupt:
        print('interrupted', file=sys.stderr); return 130
    except Exception as exc:
        code = getattr(exc, 'code', None)
        if not isinstance(code, str) or not code.replace('_', '').isalnum() or len(code) > 64:
            code = str(exc) if isinstance(exc, (RuntimeError, ValueError)) and str(exc) in {'queue_locked', 'invalid_period', 'invalid_limit', 'invalid_timeout', 'invalid_audio_limit', 'nonlocal_path', 'state_output_overlap', 'output_inside_scan_root', 'output_contains_scan_root', 'output_overlaps_export'} else 'operation_failed'
        print(code, file=sys.stderr); return 1

if __name__ == '__main__':
    raise SystemExit(main())
