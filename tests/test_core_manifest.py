import pytest
from telegram_wrapped.core.manifest import Source, Decision, Manifest


def test_manifest_roundtrip_and_missing_chat_mapping():
    raw = Source('a'*64, 'raw', 'account', None, 'mapped')
    enriched = Source('b'*64, 'enriched', 'account', 'mapped')
    manifest = Manifest((raw, enriched), (Decision('selected', 'a'*64), Decision('selected', 'b'*64), Decision('asr_preference', 'b'*64)), '2026-01-01T00:00:00+03:00', '2027-01-01T00:00:00+03:00', '1')
    assert Manifest.from_dict(manifest.to_dict()) == manifest
    assert 'path' not in str(manifest.to_dict())
    with pytest.raises(ValueError):
        Source('a'*64, 'raw', 'account', None)


def test_manifest_rejects_conflicting_sources_and_unsafe_metadata():
    raw = Source('a'*64, 'raw', 'acct', 'chat')
    for bad in ('abc', 'G'*64):
        with pytest.raises(ValueError): Source(bad, 'raw', 'acct', 'chat')
    with pytest.raises(ValueError):
        Manifest((raw, raw), (), '2026-01-01T00:00:00+03:00', '2027-01-01T00:00:00+03:00', '1')
    with pytest.raises(ValueError):
        Manifest((raw, Source('b'*64, 'enriched', 'other', 'chat')), (), '2026-01-01T00:00:00+03:00', '2027-01-01T00:00:00+03:00', '1')
    with pytest.raises(ValueError): Decision('selected', 'c'*64, 'C:/private/path')
    with pytest.raises(ValueError): Manifest.from_dict({'path': 'secret'})


def test_manifest_requires_unambiguous_selection():
    a, b = Source('a'*64, 'raw', 'acct', 'chat'), Source('b'*64, 'raw', 'acct', 'chat')
    def make(decisions):
        return Manifest((a,b), decisions, '2026-01-01T00:00:00+03:00', '2027-01-01T00:00:00+03:00', '1')
    for decisions in ((), (Decision('selected', a.sha256), Decision('selected', b.sha256)), (Decision('selected', a.sha256), Decision('selected', a.sha256, 'user_choice')), (Decision('selected', a.sha256), Decision('conflict', a.sha256)), (Decision('selected', a.sha256), Decision('asr_preference', a.sha256))):
        with pytest.raises(ValueError): make(decisions)
    assert make((Decision('selected', a.sha256), Decision('rejected', b.sha256))).sources == (a,b)


def test_unknown_role_is_only_valid_as_single_selected_source():
    unknown = Source('a'*64, 'unknown', 'acct', 'chat')
    raw = Source('b'*64, 'raw', 'acct', 'chat')
    bounds = ('2026-01-01T00:00:00+03:00', '2027-01-01T00:00:00+03:00', '1')
    value = Manifest((unknown,), (Decision('selected', unknown.sha256),), *bounds)
    assert Manifest.from_dict(value.to_dict()) == value
    with pytest.raises(ValueError):
        Manifest((unknown,), (Decision('selected', unknown.sha256), Decision('asr_preference', unknown.sha256)), *bounds)
    with pytest.raises(ValueError):
        Manifest((unknown, raw), (Decision('selected', unknown.sha256), Decision('selected', raw.sha256)), *bounds)
