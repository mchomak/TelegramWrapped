"""Conservative local media resolution; paths are never exposed over HTTP."""
from __future__ import annotations
from dataclasses import replace
import hashlib
import os
import stat
from pathlib import Path, PureWindowsPath


def _check_component(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('Media path contains a symlink or reparse point')
    return info


def resolve_media(root, relative_path):
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError('Missing media path')
    value = relative_path.strip()
    win = PureWindowsPath(value)
    if win.is_absolute() or win.drive or win.root or any(p in ('..', '.') for p in win.parts) or ':' in value or value.startswith('('):
        raise ValueError('Unsafe media path')
    base = Path(root).absolute()
    try:
        # Reject reparse points in the archive root and its parent chain too.
        for ancestor in reversed((base, *base.parents)):
            _check_component(ancestor)
        if not base.is_dir():
            raise ValueError('Archive root is not a directory')
        current = base
        for part in win.parts:
            current = current / part
            _check_component(current)
        if not current.is_file() or not current.resolve(strict=True).is_relative_to(base.resolve(strict=True)):
            raise ValueError('Media file is unavailable')
        return current
    except (OSError, RuntimeError) as exc:
        raise ValueError('Media file is unavailable') from exc


def hash_media(root, relative_path):
    path = resolve_media(root, relative_path)
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return digest


_RANKABLE_MEDIA = {
    'sticker': {'.webp', '.webm', '.tgs', '.png', '.jpg', '.jpeg', '.gif'},
    'animation': {'.gif', '.mp4', '.webm', '.mov'},
    'gif': {'.gif', '.mp4', '.webm', '.mov'},
}


def original_media_hashes(messages, roots):
    """Fingerprint available originals; thumbnails cannot identify the original."""
    by_path = {}
    hashes = {}
    for message in messages:
        allowed = _RANKABLE_MEDIA.get(message.message_type)
        if not allowed or message.service or not isinstance(message.media_path, str):
            continue
        relative = message.media_path
        if PureWindowsPath(relative).suffix.lower() not in allowed:
            continue
        for source in message.source_refs:
            root = roots.get(source)
            if root is None:
                continue
            key = (root, relative)
            if key not in by_path:
                try:
                    by_path[key] = hash_media(root, relative)
                except (ValueError, OSError):
                    by_path[key] = None
            if by_path[key] is not None:
                hashes[str(message.key.message_id)] = by_path[key]
                break
    return hashes


def with_original_media_hashes(messages, hashes):
    return [
        replace(message, metadata={**message.metadata, 'local_original_sha256': hashes[str(message.key.message_id)]})
        if str(message.key.message_id) in hashes else message
        for message in messages
    ]
