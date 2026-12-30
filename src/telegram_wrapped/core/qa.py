"""Independent, deliberately narrow checks over Telegram JSON objects.

This module does not import the application's parser or metric implementation.
Its returned actor counts are private: callers must not print or log them.
"""
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


def preflight(source):
    if not isinstance(source, dict):
        raise ValueError('unsupported_schema')
    if isinstance(source.get('messages'), list):
        return {'schema': 'single', 'chat_count': 1, 'owner_selection_needed': True}
    chats = source.get('chats')
    if isinstance(chats, dict) and isinstance(chats.get('list'), list):
        return {'schema': 'full', 'chat_count': len(chats['list']), 'owner_selection_needed': True}
    raise ValueError('unsupported_schema')


def verify_source(source, *, start, end, timezone_name='Europe/Moscow', chat_id=None):
    """Return private independent counts for a single explicitly selected chat.

    Missing timestamps remain in non-temporal counts; duplicates are rejected,
    not guessed. This narrow check does not reconcile raw/enriched copies.
    """
    shape = preflight(source)
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError('invalid_period')
    if shape['schema'] == 'full':
        if chat_id is None:
            raise ValueError('chat_selection_required')
        choices = [c for c in source['chats']['list'] if isinstance(c, dict) and c.get('id') == chat_id]
        if len(choices) != 1 or not isinstance(choices[0].get('messages'), list):
            raise ValueError('chat_selection_invalid')
        rows = choices[0]['messages']
    else:
        rows = source['messages']
    zone = ZoneInfo(timezone_name)
    counts = Counter()
    actors = Counter()
    days = set()
    seen = set()
    diagnostic = dict.fromkeys(('undated', 'date_mismatch', 'excluded_service', 'outside_period'), 0)
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), (str, int)) or isinstance(row['id'], bool) or not str(row['id']):
            raise ValueError('duplicate_or_missing_id')
        key = str(row['id'])
        if key in seen:
            raise ValueError('duplicate_or_missing_id')
        seen.add(key)
        if row.get('type') == 'service':
            diagnostic['excluded_service'] += 1
            continue
        if row.get('type') not in (None, 'message'):
            raise ValueError('unsupported_message_type')
        iso = None
        try:
            if isinstance(row.get('date'), str):
                iso = datetime.fromisoformat(row['date'])
                if iso.tzinfo is None:
                    iso = iso.replace(tzinfo=zone)
        except ValueError:
            pass
        stamp = None
        try:
            raw = row.get('date_unixtime')
            if raw is not None and not isinstance(raw, bool):
                stamp = datetime.fromtimestamp(int(raw), timezone.utc)
        except (ValueError, TypeError, OverflowError, OSError):
            pass
        if stamp is not None and iso is not None and stamp != iso:
            diagnostic['date_mismatch'] += 1
        stamp = stamp or iso
        if stamp is None:
            diagnostic['undated'] += 1
        elif not start <= stamp < end:
            diagnostic['outside_period'] += 1
            continue
        else:
            local = stamp.astimezone(zone)
            days.add(local.date())
            counts['dated'] += 1
            counts['b6'] += int(local.hour < 6)
            counts['b9'] += int(6 <= local.hour < 12)
        counts['a1'] += 1
        actor = row.get('from_id')
        actors[str(actor) if actor is not None else 'unknown'] += 1
        media_type = row.get('media_type')
        if media_type == 'audio_file':
            media_type = 'audio'
        if media_type in ('voice_message', 'audio'):
            counts['c3.' + media_type] += 1
    return {'counts': {'a1': counts['a1'], 'a10': len(days), 'b6': counts['b6'], 'b9': counts['b9'], 'dated': counts['dated'], 'c3.voice_message': counts['c3.voice_message'], 'c3.audio': counts['c3.audio']}, 'actor_counts': dict(sorted(actors.items())), 'diagnostics': diagnostic}


def verify_time_aggregates(source, *, start, end, timezone_name='Europe/Moscow', chat_id=None):
    """Independently derive selected dated fields from a Telegram JSON object.

    Undated messages do not contribute to temporal aggregates. Empty dated
    populations have no peak, rather than an invented zero-valued date.
    """
    verify_source(source, start=start, end=end, timezone_name=timezone_name, chat_id=chat_id)
    rows = _selected_chat(source, chat_id)['messages']
    zone = ZoneInfo(timezone_name)
    hours, days, months, seasons = Counter(), Counter(), Counter(), Counter()
    for row in rows:
        if row.get('type') == 'service':
            continue
        stamp = None
        try:
            raw = row.get('date_unixtime')
            if raw is not None and not isinstance(raw, bool):
                stamp = datetime.fromtimestamp(int(raw), timezone.utc)
        except (ValueError, TypeError, OverflowError, OSError):
            pass
        if stamp is None:
            try:
                stamp = datetime.fromisoformat(row['date'])
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=zone)
            except (KeyError, TypeError, ValueError):
                continue
        if not start <= stamp < end:
            continue
        local = stamp.astimezone(zone)
        hours[local.hour] += 1
        days[local.date().isoformat()] += 1
        months[local.strftime('%Y-%m')] += 1
        seasons[('winter' if local.month in (12, 1, 2) else 'spring' if local.month <= 5 else 'summer' if local.month <= 8 else 'autumn')] += 1
    peak_day = max(days.values(), default=None)
    peak_month = max(months.values(), default=None)
    return {'b1.by_hour': {hour: hours[hour] for hour in range(24)},
            'b2.count': peak_day, 'b2.dates': sorted(day for day, count in days.items() if count == peak_day),
            'b3.by_month': dict(sorted(months.items())),
            'b3.leaders': sorted(month for month, count in months.items() if count == peak_month),
            'b5.counts': {season: seasons[season] for season in ('winter', 'spring', 'summer', 'autumn')}}


def compare_counts(expected, actual):
    """Return allowlisted aggregate comparison; actual values are not returned."""
    expected_counts = expected['counts']
    if set(expected_counts) != {'a1', 'a10', 'b6', 'b9', 'dated', 'c3.voice_message', 'c3.audio'}:
        raise ValueError('invalid_expected_counts')
    missing = sorted(key for key in expected_counts if key not in actual)
    mismatch = sorted(key for key, value in expected_counts.items() if key in actual and (type(actual[key]) is not int or actual[key] != value))
    return {'checked': len(expected_counts) - len(missing), 'mismatch_ids': mismatch, 'missing_ids': missing}


def _selected_chat(source, chat_id):
    shape = preflight(source)
    if shape['schema'] == 'single':
        return source
    if chat_id is None:
        raise ValueError('chat_selection_required')
    matches = [c for c in source['chats']['list'] if isinstance(c, dict) and c.get('id') is not None and str(c['id']) == str(chat_id)]
    if len(matches) != 1 or not isinstance(matches[0].get('messages'), list):
        raise ValueError('chat_selection_invalid')
    return matches[0]


def validate_pair(raw, enriched, *, chat_id=None):
    """Check selected copies independently; only local_asr may differ."""
    left, right = _selected_chat(raw, chat_id), _selected_chat(enriched, chat_id)
    if left.get('id') is None or left.get('id') != right.get('id'):
        raise ValueError('pair_mismatch')
    def index(chat):
        result = {}
        for row in chat['messages']:
            if not isinstance(row, dict) or not isinstance(row.get('id'), (str, int)) or isinstance(row['id'], bool) or not str(row['id']):
                raise ValueError('pair_mismatch')
            key = str(row['id'])
            if key in result:
                raise ValueError('pair_mismatch')
            result[key] = {k: v for k, v in row.items() if k != 'local_asr'}
        return result
    left_index, right_index = index(left), index(right)
    if left_index != right_index:
        raise ValueError('pair_mismatch')
    return {'matched': len(left_index)}


def sample_private(source, *, seed, limit, chat_id=None):
    """Return private records sampled across simple strata, not a QA conclusion."""
    import random
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise ValueError('invalid_limit')
    rows = _selected_chat(source, chat_id)['messages']
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError('unsupported_message_type')
    rng = random.Random(seed)
    indices = list(range(len(rows)))
    rng.shuffle(indices)
    groups = {}
    for index in indices:
        row = rows[index]
        date = row.get('date')
        month = date[:7] if isinstance(date, str) else 'unknown'
        key = (str(row.get('from_id')), month, str(row.get('media_type')), str(row.get('type')))
        groups.setdefault(key, []).append(index)
    selected = []
    while groups and len(selected) < limit:
        for key in list(groups):
            selected.append(groups[key].pop())
            if not groups[key]:
                del groups[key]
            if len(selected) == limit:
                break
    return [rows[index] for index in selected]


def sample_sessions_private(source, *, seed, limit=20, chat_id=None, timezone_name='Europe/Moscow', start=None, end=None):
    """Sample provisional dated sessions; these are not response validation."""
    import random
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
        raise ValueError('invalid_limit')
    zone = ZoneInfo(timezone_name)
    dated = []
    for position, row in enumerate(_selected_chat(source, chat_id)['messages']):
        if not isinstance(row, dict) or row.get('type') == 'service':
            continue
        stamp = None
        try:
            raw = row.get('date_unixtime')
            if raw is not None and not isinstance(raw, bool):
                stamp = datetime.fromtimestamp(int(raw), timezone.utc)
        except (ValueError, TypeError, OverflowError, OSError):
            pass
        if stamp is None:
            try:
                stamp = datetime.fromisoformat(row['date'])
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=zone)
            except (KeyError, TypeError, ValueError):
                continue
        stamp = stamp.astimezone(timezone.utc)
        if (start is not None and stamp < start.astimezone(timezone.utc)) or (end is not None and stamp >= end.astimezone(timezone.utc)):
            continue
        dated.append((stamp, position, row))
    dated.sort(key=lambda item: (item[0], item[1]))
    sessions = []
    previous = None
    for stamp, _, row in dated:
        if previous is None or (stamp - previous).total_seconds() >= 10800:
            sessions.append([])
        sessions[-1].append(row)
        previous = stamp
    indices = random.Random(seed).sample(range(len(sessions)), min(limit, len(sessions)))
    return [sessions[i] for i in sorted(indices)]


def _main(argv):
    """Preflight only; real analysis/report writing is intentionally unavailable."""
    import json
    from pathlib import Path
    import sys
    if len(argv) >= 2 and argv[0] in ('--verify', '--verify-summary'):
        options = argv[2:]
        if len(options) % 2 or any(options[i] not in ('--raw', '--chat-id') for i in range(0, len(options), 2)) or len(set(options[::2])) != len(options[::2]):
            print('{"error":"invalid_arguments"}')
            return 2
        opts = dict(zip(options[::2], options[1::2]))
        try:
            summary = verify_file(argv[1], raw_path=opts.get('--raw'), chat_id=opts.get('--chat-id'), write_report=argv[0] == '--verify')
        except Exception:
            print('{"error":"verification_failed"}')
            return 1
        print(json.dumps(summary, ensure_ascii=True))
        return 0
    if len(argv) != 2 or argv[0] != '--preflight':
        print('{"error":"invalid_arguments"}')
        return 2
    try:
        source = json.loads(Path(argv[1]).read_text(encoding='utf-8-sig'), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        output = preflight(source)
    except Exception:
        print('{"error":"preflight_failed"}')
        return 1
    print(json.dumps(output, ensure_ascii=True))
    return 0


from pathlib import Path

_PRIVATE_ROOT = Path(__file__).resolve().parents[3] / 'data_local' / 'qa_reports'


def _windows_private_acl(path, *, initialize=False):
    """Protect a new empty directory or verify a file's inherited allow rules."""
    import base64
    import os
    import subprocess
    script = r'''
$ErrorActionPreference = 'Stop'
$p = $env:TW_QA_ACL_PATH
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
$item = Get-Item -LiteralPath $p -Force
if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'reparse' }
if ($env:TW_QA_ACL_INIT -eq '1') {
  if (-not $item.PSIsContainer -or @(Get-ChildItem -LiteralPath $p -Force).Count -ne 0) { throw 'not empty' }
  $acl = Get-Acl -LiteralPath $p
  $acl.SetAccessRuleProtection($true, $false)
  $rule = New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
  $acl.AddAccessRule($rule)
  Set-Acl -LiteralPath $p -AclObject $acl
}
$acl = Get-Acl -LiteralPath $p
if ($env:TW_QA_ACL_INIT -eq '1' -and -not $acl.AreAccessRulesProtected) { throw 'unprotected' }
$rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object { $_.AccessControlType -eq 'Allow' })
if ($rules.Count -eq 0) { throw 'missing' }
foreach ($rule in $rules) { if ($rule.IdentityReference.Value -ne $sid.Value) { throw 'other identity' } }
'''
    env = dict(os.environ, TW_QA_ACL_PATH=str(path), TW_QA_ACL_INIT='1' if initialize else '0')
    encoded = base64.b64encode(script.encode('utf-16le')).decode('ascii')
    try:
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        if result.returncode:
            raise ValueError('private_acl_unavailable')
    except (OSError, subprocess.SubprocessError):
        raise ValueError('private_acl_unavailable') from None


def _prepare_private_root():
    """Reject reparse points in the output path before creating private files."""
    root = _PRIVATE_ROOT.absolute()
    for part in reversed((root, *root.parents)):
        if part.exists() or part.is_symlink():
            stat = part.lstat()
            if part.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400 or not part.is_dir():
                raise ValueError('unsafe_report_root')
        else:
            part.mkdir()
            stat = part.lstat()
            if part.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400:
                raise ValueError('unsafe_report_root')
    return root


def verify_file(source_path, *, raw_path=None, chat_id=None, write_report=True):
    """Write sensitive evidence under the private root; return safe counts only.

    The output guard still needs independent review before any real-data use.
    """
    import hashlib
    import json
    import os
    import uuid
    from .sources import load_messages
    from ..analytics.context import AnalysisContext
    from ..analytics.models import AnalysisConfig
    from ..analytics.quantitative import compute_quantitative

    def read(path):
        path = Path(path).absolute()
        for part in (path, *path.parents):
            stat = part.lstat()
            if part.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400:
                raise ValueError('unsafe_source')
        if not path.is_file():
            raise ValueError('unsafe_source')
        data = path.read_bytes()
        parsed = json.loads(data.decode('utf-8-sig'), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        return data, parsed

    content, source = read(source_path)
    selected = _selected_chat(source, chat_id)
    selected_id = selected.get('id')
    if selected_id is None or isinstance(selected_id, bool) or not isinstance(selected_id, (str, int)) or not str(selected_id):
        raise ValueError('chat_selection_invalid')
    raw_content = None
    if raw_path is not None:
        raw_content, raw = read(raw_path)
        validate_pair(raw, source, chat_id=chat_id)
    config = AnalysisConfig()
    # verify_source takes the selected raw object and never calls production parsing.
    expected = verify_source(selected, start=config.period_start, end=config.period_end, timezone_name=config.timezone)
    messages = load_messages(source_path, str(selected_id))
    metrics = compute_quantitative(AnalysisContext.from_messages(messages, config))
    actual = {}
    if metrics['a1'].status != 'unavailable':
        actual = {'a1': metrics['a1'].value, 'a10': metrics['a10'].value,
                  'b6': metrics['b6'].value['night_count'], 'b9': metrics['b9'].value['morning_count'],
                  'dated': metrics['b6'].value['dated_count'], 'c3.voice_message': metrics['c3'].value['voice_message'],
                  'c3.audio': metrics['c3'].value['audio']}
    # Abort rather than reporting a mixed snapshot if a selected file changed.
    if hashlib.sha256(Path(source_path).read_bytes()).digest() != hashlib.sha256(content).digest():
        raise ValueError('source_changed')
    if raw_path is not None and hashlib.sha256(Path(raw_path).read_bytes()).digest() != hashlib.sha256(raw_content).digest():
        raise ValueError('source_changed')
    comparison = compare_counts(expected, actual)
    sample = sample_private(selected, seed=20261230, limit=100)
    summary = {**comparison, 'sample_count': len(sample), 'owner_checks': 'awaiting_review'}
    if not write_report:
        return summary
    report = {'version': 1, 'expected': expected, 'actual': actual, 'comparison': comparison,
              'sample_seed': 20261230, 'sample': sample,
              'sessions': sample_sessions_private(selected, seed=20261230, limit=20, start=config.period_start, end=config.period_end),
              'manual_annotations': [],
              'annotation_format': {'metric_id': 'catalog ID', 'sample_reference': 'local message or session reference', 'expected': 'owner observation', 'classification': 'true_positive / false_positive / false_negative / other', 'notes': 'optional local evidence'},
              'limitations': ['owner checks pending', 'session sample provisional; missing dates excluded; boundary completeness unknown', 'manual labels not supplied', 'coverage not established']}
    root = _prepare_private_root()
    private_dir = root / uuid.uuid4().hex
    private_dir.mkdir(mode=0o700)
    if os.name == 'nt':
        _windows_private_acl(private_dir, initialize=True)
    elif private_dir.stat().st_mode & 0o077:
        raise ValueError('private_acl_unavailable')
    path = private_dir / 'report.json'
    temporary = private_dir / '.report.tmp'
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    descriptor = os.open(temporary, flags, 0o600)
    if os.name == 'nt':
        try:
            _windows_private_acl(temporary)
        except Exception:
            os.close(descriptor)
            raise
    with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    if os.name == 'nt':
        _windows_private_acl(path)
    return summary


if __name__ == '__main__':
    import sys
    raise SystemExit(_main(sys.argv[1:]))
