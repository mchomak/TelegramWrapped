"""Discover explicit-pair candidates in the selected local file's folder.

Candidates are suggestions only, never an implicit choice or merge. Filename is
returned for display; it must never be accepted as a server-side path from an
untrusted HTTP request. Source and candidate archives are not modified.
"""
from pathlib import Path
import os
import itertools

MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 256
MAX_CANDIDATES = 32

def _local_drive(path):
    if os.name != "nt":
        return True
    import ctypes
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if not drive or drive.startswith("\\\\"):
        return False
    return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") in (2, 3, 6)

from .sources import inspect_source, load_pair


def find_candidates(source_path, *, chat_id, account_id=None, chat_id_override=None):
    source = Path(source_path)
    if str(source).startswith(('\\\\', '//')):
        raise ValueError('network paths are not supported')
    if not isinstance(chat_id, str) or not chat_id:
        raise ValueError('explicit chat ID required')
    if not _local_drive(source):
        raise ValueError('network or unknown drive is not supported')
    if source.suffix.casefold() != '.json' or source.is_symlink() or not source.is_file():
        raise ValueError('source must be an ordinary local file')
    if source.stat().st_size > MAX_JSON_BYTES:
        raise ValueError('source exceeds discovery size limit; choose a pair manually')
    selected = inspect_source(source, account_id, chat_id_override)
    chats = [chat for chat in selected['chats'] if chat['id'] == chat_id]
    if len(chats) != 1:
        raise ValueError('selected chat not found or ambiguous')
    selected_chat = chats[0]
    candidates = []
    skipped_oversized = 0
    scanned = 0
    with os.scandir(source.parent) as directory:
        entries = list(itertools.islice(directory, MAX_ENTRIES + 1))
    truncated = len(entries) > MAX_ENTRIES
    for entry in entries[:MAX_ENTRIES]:
        path = Path(entry.path)
        if path.suffix.casefold() != '.json':
            continue
        if path == source or path.is_symlink() or not path.is_file():
            continue
        if scanned >= MAX_CANDIDATES:
            truncated = True
            break
        scanned += 1
        try:
            if path.stat().st_size > MAX_JSON_BYTES:
                skipped_oversized += 1
                continue
            info = inspect_source(path, account_id, chat_id_override)
            matching_chats = [chat for chat in info['chats'] if chat['id'] == chat_id]
            if len(matching_chats) != 1:
                continue
            candidate_chat = matching_chats[0]
            selected_asr = selected_chat['asr_present'] > 0
            candidate_asr = candidate_chat['asr_present'] > 0
            if selected_asr == candidate_asr:
                continue
            raw, enriched = (path, source) if selected_asr else (source, path)
            try:
                load_pair(raw, enriched, chat_id, account_id, chat_id_override)
                status = 'matching'
            except ValueError:
                status = 'conflict'
            candidates.append({'filename': path.name, 'sha256': info['sha256'], 'status': status,
                               'message_count': candidate_chat['message_count'],
                               'asr_present': candidate_chat['asr_present']})
        except (OSError, ValueError, TypeError):
            continue
    return {'requires_explicit_selection': True, 'candidates': candidates,
            'truncated': truncated, 'skipped_oversized': skipped_oversized}
