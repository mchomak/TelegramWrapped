import unittest
from telegram_wrapped.enrich import choose_transcript

class EnrichTests(unittest.TestCase):
    def test_only_exact_matching_record_and_hash(self):
        source = {'chat_key':'user:1', 'message_id':'3', 'sender_id':'user1', 'date':'d', 'media_type':'voice_message', 'file':'a.ogg'}
        row = {'status':'completed', 'source':dict(source), 'source_sha256':'abc', 'text':'forwarded speech'}
        self.assertEqual(choose_transcript(source, 'abc', [row])['text'], 'forwarded speech')
        self.assertIsNone(choose_transcript(source, 'changed', [row]))
        self.assertIsNone(choose_transcript(dict(source, message_id='4'), 'abc', [row]))

    def test_conflicting_versions_are_not_guessed(self):
        source = {'chat_key':'user:1', 'message_id':'3', 'sender_id':'user1', 'date':'d', 'media_type':'voice_message', 'file':'a.ogg'}
        row = {'status':'completed', 'source':source, 'source_sha256':'abc', 'text':'one'}
        other = dict(row, text='two')
        self.assertIsNone(choose_transcript(source, 'abc', [row, other]))
