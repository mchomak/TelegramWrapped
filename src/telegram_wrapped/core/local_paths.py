"""Confinement for explicitly selected local source files."""
import os
from pathlib import Path, PureWindowsPath


def resolve_source(root, relative):
    root = Path(root)
    value = str(relative)
    path = Path(value)
    if not value or path.is_absolute() or PureWindowsPath(value).is_absolute() or PureWindowsPath(value).drive or any(part in ('..', '.') for part in path.parts):
        raise ValueError('invalid_source_path')
    if root.is_symlink() or not root.is_dir():
        raise ValueError('invalid_source_root')
    current = root
    for part in path.parts:
        current = current / part
        stat = current.lstat()
        if current.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400:
            raise ValueError('source_link_forbidden')
    if not current.is_file() or current.suffix.lower() != '.json':
        raise ValueError('invalid_source_file')
    if not current.resolve().is_relative_to(root.resolve()):
        raise ValueError('invalid_source_path')
    return current
