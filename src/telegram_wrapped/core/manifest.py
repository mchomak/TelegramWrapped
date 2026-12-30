"""Validated portable source decisions; contains no paths or message content."""
from dataclasses import asdict, dataclass
from datetime import datetime
import re


def _identifier(value):
    return isinstance(value, str) and bool(value) and len(value) <= 128 and re.fullmatch(r'[A-Za-z0-9_.:-]+', value) is not None


@dataclass(frozen=True, slots=True)
class Source:
    sha256: str
    role: str
    account_namespace: str
    chat_id: str | None
    mapped_chat_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', self.sha256): raise ValueError('invalid sha256')
        if self.role not in ('raw', 'enriched', 'unknown'): raise ValueError('invalid source role')
        if not _identifier(self.account_namespace): raise ValueError('invalid account namespace')
        if self.chat_id is not None and not _identifier(self.chat_id): raise ValueError('invalid chat ID')
        if self.mapped_chat_id is not None and not _identifier(self.mapped_chat_id): raise ValueError('invalid chat mapping')
        if self.chat_id is None and self.mapped_chat_id is None: raise ValueError('explicit chat mapping required')
        if self.chat_id is not None and self.mapped_chat_id not in (None, self.chat_id): raise ValueError('conflicting mapping')


@dataclass(frozen=True, slots=True)
class Decision:
    kind: str
    source_sha256: str
    reason: str | None = None

    def __post_init__(self):
        if self.kind not in ('selected', 'rejected', 'conflict', 'asr_preference'): raise ValueError('invalid decision')
        if not isinstance(self.source_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', self.source_sha256): raise ValueError('invalid digest')
        if self.reason is not None and self.reason not in ('field_conflict', 'history_mismatch', 'user_choice', 'other'): raise ValueError('invalid reason code')


@dataclass(frozen=True, slots=True)
class Manifest:
    sources: tuple[Source, ...]
    decisions: tuple[Decision, ...]
    requested_start: str
    requested_end: str
    method_version: str

    def __post_init__(self):
        if not isinstance(self.sources, tuple) or not self.sources or any(not isinstance(s, Source) for s in self.sources): raise ValueError('sources required')
        if not isinstance(self.decisions, tuple) or any(not isinstance(d, Decision) for d in self.decisions): raise ValueError('invalid decisions')
        digests = [s.sha256 for s in self.sources]
        if len(set(digests)) != len(digests): raise ValueError('duplicate sources')
        if len({(s.account_namespace, s.chat_id or s.mapped_chat_id) for s in self.sources}) != 1: raise ValueError('conflicting source identity')
        if any(d.source_sha256 not in digests for d in self.decisions): raise ValueError('unknown decision source')
        if len({(d.kind, d.source_sha256) for d in self.decisions}) != len(self.decisions): raise ValueError('duplicate decision')
        selected = {d.source_sha256 for d in self.decisions if d.kind == 'selected'}
        if not selected: raise ValueError('at least one selected source required')
        roles = [s.role for s in self.sources if s.sha256 in selected]
        if len(set(roles)) != len(roles): raise ValueError('multiple selected sources for same role')
        if 'unknown' in roles and len(roles) != 1: raise ValueError('unknown role requires a single selected source')
        for s in self.sources:
            kinds = {d.kind for d in self.decisions if d.source_sha256 == s.sha256}
            if 'selected' in kinds and ('rejected' in kinds or 'conflict' in kinds): raise ValueError('conflicting decision')
            if 'asr_preference' in kinds and (s.role != 'enriched' or 'selected' not in kinds): raise ValueError('invalid ASR preference')
        try:
            start, end = datetime.fromisoformat(self.requested_start), datetime.fromisoformat(self.requested_end)
            if start.utcoffset() is None or end.utcoffset() is None or start >= end: raise ValueError('invalid interval')
        except (TypeError, ValueError) as exc: raise ValueError('invalid interval') from exc
        if not _identifier(self.method_version): raise ValueError('invalid method version')

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or set(data) != {'sources', 'decisions', 'requested_start', 'requested_end', 'method_version'}: raise ValueError('invalid manifest fields')
        try:
            return cls(tuple(Source(**s) for s in data['sources']), tuple(Decision(**d) for d in data['decisions']), data['requested_start'], data['requested_end'], data['method_version'])
        except (TypeError, KeyError) as exc: raise ValueError('invalid manifest') from exc
