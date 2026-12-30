from telegram_wrapped.analytics.models import Message, MessageKey
from telegram_wrapped.core.coverage import asr_coverage


def test_coverage_by_type_and_sender_with_unknown_duration():
    records = [
        Message(MessageKey(None, 'g', 1), actor_id='a', message_type='voice_message', duration_seconds=10, asr_status='completed', spoken_text='words'),
        Message(MessageKey(None, 'g', 2), actor_id='a', message_type='video_message', duration_seconds=None, asr_status='failed'),
        Message(MessageKey(None, 'g', 3), actor_id=None, message_type='video', duration_seconds=0),
        Message(MessageKey(None, 'g', 4), actor_id='b', message_type='audio', duration_seconds=5, asr_status='completed', spoken_text=''),
        Message(MessageKey(None, 'g', 5), actor_id='b', message_type='text'),
    ]
    result = asr_coverage(records)
    assert result['total']['eligible'] == 4
    assert result['total']['completed'] == 1
    assert result['total']['failed'] == 1
    assert result['total']['missing'] == 1
    assert result['total']['invalid_completed'] == 1
    assert result['total']['known_duration_seconds'] == 15
    assert result['total']['unknown_duration_count'] == 1
    assert result['by_type']['video_message']['known_duration_seconds'] is None
    assert result['by_type']['video']['known_duration_seconds'] == 0
    assert result['by_sender']['a']['eligible'] == 2
    assert result['unknown_sender']['eligible'] == 1
    assert result['status'] == 'partial'
    assert 'speaker' in result['sender_note']


def test_empty_coverage_is_unknown_not_zero_percent():
    result = asr_coverage([])
    assert result['total']['completed_fraction'] is None
    assert result['status'] == 'unavailable'


def test_media_alias_mime_and_missing_file_are_classified():
    records = [
        Message(MessageKey(None, 'g', 1), message_type='video_file', media_type='video_file', media_path='v.mp4'),
        Message(MessageKey(None, 'g', 2), message_type='file', media_path='x.bin', media_mime_type='video/mp4'),
        Message(MessageKey(None, 'g', 3), message_type='voice_message', media_type='voice_message'),
        Message(MessageKey(None, 'g', 4), message_type='file', media_path='(File not included. Change data exporting settings to download.)', media_mime_type='audio/ogg'),
        Message(MessageKey(None, 'g', 5), message_type='file', media_path='file.txt', media_mime_type='text/plain'),
    ]
    result = asr_coverage(records)
    assert result['total']['eligible'] == 4
    assert result['by_type']['video']['eligible'] == 2
    assert result['by_type']['voice_message']['eligible'] == 1
    assert result['by_type']['audio']['eligible'] == 1
    assert result['total']['unknown_duration_count'] == 4
