"""Aggregate ASR coverage over already-normalized records; never opens media."""
from collections import defaultdict
from ..discovery import _kind

_TYPES = ('voice_message', 'audio', 'video_message', 'video')


def _coverage_type(message):
    if message.message_type in _TYPES:
        return message.message_type
    # Classify aliases and generic file records using the existing ASR discovery
    # rules; this inspects metadata only, never the referenced file.
    metadata = {'type': 'message', 'media_type': message.media_type or message.message_type}
    if message.media_mime_type is not None:
        metadata['mime_type'] = message.media_mime_type
    if message.media_path is not None:
        metadata['file'] = message.media_path
    kind = _kind(metadata)
    return {'audio_file': 'audio', 'video_file': 'video'}.get(kind, kind)


def _summarize(messages):
    known = [m.duration_seconds for m in messages if m.duration_seconds is not None]
    completed = [m for m in messages if m.asr_status == 'completed' and m.spoken_text.strip()]
    complete_known = [m.duration_seconds for m in completed if m.duration_seconds is not None]
    return {
        'eligible': len(messages),
        'completed': len(completed),
        'failed': sum(m.asr_status in ('failed', 'error') for m in messages),
        'missing': sum(m.asr_status is None for m in messages),
        'invalid_completed': sum(m.asr_status == 'completed' and not m.spoken_text.strip() for m in messages),
        'other_status': sum(m.asr_status not in (None, 'completed', 'failed', 'error') for m in messages),
        'completed_fraction': len(completed) / len(messages) if messages else None,
        'known_duration_seconds': sum(known) if known else None,
        'known_duration_count': len(known),
        'unknown_duration_count': len(messages) - len(known),
        'completed_known_duration_seconds': sum(complete_known) if complete_known else None,
        'completed_unknown_duration_count': len(completed) - len(complete_known),
    }


def asr_coverage(messages):
    """Return local aggregates by media type and sender, not speaker identity.

    This summarizes supplied records only; export-period completeness is unknown.
    """
    eligible = [m for m in messages if not m.service and _coverage_type(m) in _TYPES]
    senders = defaultdict(list)
    for message in eligible:
        senders[message.actor_id].append(message)
    total = _summarize(eligible)
    return {'total': total,
            'by_type': {kind: _summarize([m for m in eligible if _coverage_type(m) == kind]) for kind in _TYPES},
            'by_sender': {key: _summarize(value) for key, value in senders.items() if key is not None},
            'unknown_sender': _summarize(senders.get(None, [])),
            'status': 'partial' if eligible else 'unavailable',
            'sender_note': 'Message sender is not necessarily the recorded speaker.',
            'coverage_note': 'Only supplied records are observed; export-period coverage is not inferred.'}
