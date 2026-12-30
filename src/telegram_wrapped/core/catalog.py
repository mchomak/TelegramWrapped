"""Read normative labels and exact-ID definitions without ambiguous matches."""
from pathlib import Path
import hashlib
from ..analytics.registry import METRIC_DEFINITIONS


def load_documents(project_root=None):
    root = Path(project_root) if project_root is not None else Path(__file__).resolve().parents[3]
    result = {}
    for name in ('METRICS_CATALOG.md', 'METRICS_DEFINITIONS.md'):
        try:
            raw = (root / name).read_bytes()
            result[name] = {'text': raw.decode('utf-8-sig'), 'sha256': hashlib.sha256(raw).hexdigest()}
        except FileNotFoundError:
            result[name] = {'text': '', 'sha256': None}
    return result


def load_catalog(project_root=None, *, documents=None):
    docs = documents if documents is not None else load_documents(project_root)
    names = {}
    duplicates = set()
    category = ''
    for line in docs['METRICS_CATALOG.md']['text'].splitlines():
        if line.startswith('## '):
            category = line[3:].strip()
        elif line.startswith('|'):
            cells = [x.strip() for x in line.strip().strip('|').split('|')]
            if len(cells) >= 3 and cells[0] in METRIC_DEFINITIONS:
                key = cells[0]
                if key in names:
                    duplicates.add(key)
                names[key] = {'name': cells[1], 'category': category, 'level': METRIC_DEFINITIONS[key].level}
    for key in duplicates:
        names.pop(key, None)
    definitions = {}
    duplicates = set()
    for line in docs['METRICS_DEFINITIONS.md']['text'].splitlines():
        if not line.startswith('|'):
            continue
        cells = [part.strip() for part in line.strip().strip('|').split('|', 2)]
        if len(cells) == 3 and cells[0] in METRIC_DEFINITIONS:
            if cells[0] in definitions:
                duplicates.add(cells[0])
            definitions[cells[0]] = cells[2] or None
    for key in duplicates:
        definitions[key] = None
    return {key: {**names.get(key, {'name': key, 'category': 'Другие', 'level': definition.level}),
                  'definition': definitions.get(key)} for key, definition in METRIC_DEFINITIONS.items()}
