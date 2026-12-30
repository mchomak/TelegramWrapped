"""Versioned fingerprints for possible future analysis-result caching.

This module does not read files or cache results. The caller must obtain source
hashes from bytes it actually imported, verify media fingerprints itself, and
supply every import/matching decision in the manifest. A digest alone is not
proof that an input was read or a media inventory was complete.

Integration prerequisite: neither the current CLI nor the private UI run format
preserves all of this fingerprint's required inputs: matching decisions, the
complete AnalysisConfig (including declared coverage), explicit LexicalOptions,
media inventory/policy, and immutable versions of code and registry. A caller
must capture those values at execution time from verified inputs; do not invent
defaults when reopening an older run, and do not use its portable export as a
cache record. The key identifies inputs, not completion or integrity of a saved
result; a cache implementation must validate those separately before reuse.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import datetime
import hashlib
import json
import math
import re
from typing import Any

from ..analytics.lexical import LexicalOptions
from ..analytics.models import AnalysisConfig

_KEY_SCHEMA = 'telegram-wrapped-cache-key-1'
_SHA256 = re.compile(r'^[0-9a-fA-F]{64}$')


def _digest(value: Any) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError('expected a SHA-256 digest')
    return value.lower()


def _canonical(value: Any) -> Any:
    """Encode values with type tags; dictionaries and sets are order independent."""
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError('non-finite input is not canonical')
        return {'$float': value.hex()}
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise ValueError('datetime must have an offset')
        return {'$datetime': value.isoformat()}
    if is_dataclass(value) and not isinstance(value, type):
        return {'$fields': [[f.name, _canonical(getattr(value, f.name))] for f in fields(value)]}
    if isinstance(value, Mapping):
        pairs = [[_canonical(k), _canonical(v)] for k, v in value.items()]
        pairs.sort(key=lambda p: _json(p[0]))
        return {'$map': pairs}
    if isinstance(value, tuple):
        return {'$tuple': [_canonical(v) for v in value]}
    if isinstance(value, list):
        return {'$list': [_canonical(v) for v in value]}
    if isinstance(value, (set, frozenset)):
        members = [_canonical(v) for v in value]
        members.sort(key=_json)
        return {'$set': members}
    raise TypeError(f'unsupported cache-key value type: {type(value).__name__}')


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def cache_fingerprint(*, source_manifest: Mapping[str, Any], account_id: str | None,
                      chat_id: str, config: AnalysisConfig, lexical_options: LexicalOptions,
                      code_version: str, registry_version: str, media_mode: str,
                      media_fingerprints: Mapping[str, str], media_inventory_complete: bool) -> str:
    """Return a deterministic SHA-256 fingerprint of explicit analysis inputs.

    ``source_manifest`` must contain ``sources`` (ordered list of mappings with
    role and SHA-256) and ``decisions`` (mapping). Any additional manifest
    metadata is included. ``media_mode`` is ``verified`` (caller's inventory of
    verified bytes) or ``unhashed`` (explicitly no media hashes). Inventory
    completeness is a caller assertion, not a verification performed here.
    A trustworthy code version must change when any calculation or default
    dictionary changes; registry version must cover registry/method changes.
    Never use this function to cache a partial, failed, or cancelled run.
    """
    if not isinstance(source_manifest, Mapping):
        raise TypeError('source manifest must be a mapping')
    sources = source_manifest.get('sources')
    if not isinstance(sources, list) or not sources or not isinstance(source_manifest.get('decisions'), Mapping):
        raise ValueError('manifest requires sources and explicit decisions')
    # Retain every field, including extra caller decisions, while normalizing hashes.
    normalized_sources = []
    for source in sources:
        if not isinstance(source, Mapping) or not isinstance(source.get('role'), str) or not source['role'].strip():
            raise ValueError('each source requires a role')
        normalized_sources.append({**source, 'sha256': _digest(source.get('sha256'))})
    manifest = {**source_manifest, 'sources': normalized_sources}
    if account_id is not None and (not isinstance(account_id, str) or not account_id):
        raise ValueError('account ID must be an explicit non-empty string or None')
    if not isinstance(chat_id, str) or not chat_id.strip():
        raise ValueError('chat ID is required')
    if not isinstance(config, AnalysisConfig) or not isinstance(config.owner_id, str) or not config.owner_id.strip():
        raise ValueError('analysis configuration and owner ID are required')
    if not isinstance(lexical_options, LexicalOptions):
        raise TypeError('explicit lexical options are required')
    if any(not isinstance(v, str) or not v.strip() for v in (code_version, registry_version)):
        raise ValueError('code and registry versions are required')
    if media_mode not in ('verified', 'unhashed') or media_inventory_complete is not True:
        raise ValueError('explicit media policy and complete inventory assertion are required')
    if not isinstance(media_fingerprints, Mapping):
        raise TypeError('media fingerprint mapping is required')
    if media_mode == 'unhashed' and media_fingerprints:
        raise ValueError('unhashed mode cannot have media fingerprints')
    if any(not isinstance(k, str) or not k for k in media_fingerprints):
        raise ValueError('media IDs must be non-empty strings')
    media = {key: _digest(value) for key, value in media_fingerprints.items()}
    payload = {'schema': _KEY_SCHEMA, 'manifest': manifest, 'account_id': account_id,
               'chat_id': chat_id, 'config': config, 'lexical_options': lexical_options,
               'code_version': code_version, 'registry_version': registry_version,
               'media_mode': media_mode, 'media_fingerprints': media}
    return hashlib.sha256(_json(_canonical(payload)).encode('utf-8')).hexdigest()


# Shared CLI/UI result serialization and cache storage.
from enum import Enum
from datetime import date
from pathlib import Path
import os
import tempfile
from ..analytics.registry import METRIC_DEFINITIONS

def plain_result(value):
    if dataclasses.is_dataclass(value):
        return {f.name: plain_result(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): plain_result(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_result(v) for v in value]
    return value


def code_version():
    root = Path(__file__).resolve().parent.parent
    digest = hashlib.sha256()
    for directory in (root / 'analytics', root / 'core'):
        for path in sorted(directory.glob('*.py')):
            digest.update(path.name.encode('utf-8'))
            digest.update(path.read_bytes())
    return digest.hexdigest()


def load_cached_metrics(path, key):
    try:
        envelope = json.loads(path.read_text(encoding='utf-8'))
        metrics = envelope['metrics']
        encoded = json.dumps(metrics, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
        if (envelope['schema'] != 1 or envelope['key'] != key or
                hashlib.sha256(encoded).hexdigest() != envelope['digest'] or
                not isinstance(metrics, dict) or set(metrics) != set(METRIC_DEFINITIONS) or
                any(not isinstance(m, dict) or m.get('metric_id') != k or m.get('status') in (None, 'error') for k, m in metrics.items())):
            return None
        return metrics
    except (OSError, ValueError, TypeError, KeyError):
        return None


def save_cached_metrics(path, key, metrics):
    if (not isinstance(metrics, dict) or set(metrics) != set(METRIC_DEFINITIONS)
            or any(not isinstance(m, dict) or m.get('metric_id') != k or m.get('status') in (None, 'error') for k, m in metrics.items())):
        raise ValueError('only complete successful metric sets may be cached')
    encoded = json.dumps(metrics, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    envelope = {'schema': 1, 'key': key, 'digest': hashlib.sha256(encoded).hexdigest(), 'metrics': metrics}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(envelope, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
