import json
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from telegram_wrapped.discovery import scan

ZONE = ZoneInfo('Europe/Moscow')
SINCE = datetime(2025, 12, 1, tzinfo=ZONE)

class DiscoveryTests(unittest.TestCase):
    def test_transfer_backup_is_excluded_from_parent_scan(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            backup = root / 'private_transfer' / 'chat'
            backup.mkdir(parents=True)
            (backup / 'result.json').write_text(json.dumps({'messages': [
                {'id': 1, 'date': '2025-12-01', 'file': 'missing.ogg'}
            ]}), encoding='utf-8')
            media, _ = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual(media, [])
            selected, _ = scan(backup, SINCE, None, ZONE, ZONE)
            self.assertEqual(len(selected), 1)

    def test_single_chat_dates_and_missing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'voice.ogg').write_bytes(b'synthetic')
            (root / 'result.json').write_text(json.dumps({'id': 4, 'messages': [
                {'id': 1, 'date': '2025-11-30T23:59:59', 'media_type': 'voice_message', 'file': 'voice.ogg'},
                {'id': 2, 'date': '2025-12-01T00:00:00', 'media_type': 'voice_message', 'file': 'voice.ogg'},
                {'id': 3, 'date': '2025-12-01T00:00:01', 'media_type': 'voice_message', 'file': 'missing.ogg'},
                {'id': 4, 'date_unixtime': 'broken', 'date': '2025-12-01T00:00:01', 'media_type': 'voice_message', 'file': 'voice.ogg'}
            ]}), encoding='utf-8')
            media, report = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual([x.message_id for x in media], ['2', '3'])
            self.assertIsNotNone(media[0].sha256)
            self.assertEqual(media[1].unavailable_reason, 'missing')
            self.assertEqual(report['invalid_dates'], 1)
            self.assertEqual(report['outside_period'], 1)

if __name__ == '__main__':
    unittest.main()

class InventoryTests(unittest.TestCase):
    def test_account_duplicates_conflicts_and_types(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for directory in ('a', 'b', 'c'):
                (root / directory).mkdir()
            (root / 'b' / 'звук.ogg').write_bytes(b'one')
            (root / 'c' / 'звук.ogg').write_bytes(b'two')
            for directory in ('a', 'b', 'c'):
                chat = {'id': 100, 'type': 'personal_chat', 'messages': [{'id': 10, 'date': '2025-12-01T01:00:00+03:00', 'media_type': 'voice_message', 'file': 'звук.ogg', 'duration_seconds': 5}]}
                (root / directory / 'result.json').write_text(json.dumps({'chats': {'list': [chat]}}), encoding='utf-8')
            media, report = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual(len(media), 2)
            self.assertEqual((report['duplicates'], report['unverified_matches'], report['conflicts']), (0, 1, 1))
            self.assertEqual(report['availability'], {'available': 2})
            self.assertEqual(report['duration_seconds'], 10)
            self.assertNotEqual(media[0].key, media[1].key)
            self.assertNotIn('звук', json.dumps(report, ensure_ascii=False))

    def test_unsafe_paths_and_diagnostics(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'bad').mkdir()
            (root / 'bad' / 'result.json').write_text('{', encoding='utf-8')
            (root / 'result.html').write_text('', encoding='utf-8')
            (root / 'result2.json').write_text('', encoding='utf-8')
            paths = ['../outside.ogg', 'C:\\outside.ogg', '(File not included)', 'none.ogg', '.. /outside.ogg', 'CON.ogg', 'a. /x.ogg', 'file.ogg:stream']
            messages = [{'id': i, 'date': '2025-12-01', 'media_type': 'audio_file', 'file': p} for i, p in enumerate(paths)]
            (root / 'result.json').write_text(json.dumps({'messages': messages}), encoding='utf-8')
            media, report = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual([x.unavailable_reason for x in media], ['unsafe_path', 'unsafe_path', 'unavailable', 'missing', 'unsafe_path', 'unsafe_path', 'unsafe_path', 'unsafe_path'])
            self.assertEqual((report['invalid_json'], report['html_sources'], report['split_sources']), (1, 1, 1))

    def test_unix_precedence_upper_bound_and_distinct_chat_ids(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            messages = [{'id': 1, 'date_unixtime': '1764536400', 'date': '2000-01-01', 'mime_type': 'audio/ogg', 'file': 'missing.ogg'}, {'id': 2, 'date': '2025-12-01T00:00:01+03:00', 'file': 'missing.mp4'}]
            (root / 'result.json').write_text(json.dumps({'chats': {'list': [{'id': 1, 'messages': messages}, {'id': 2, 'messages': messages[:1]}]}}), encoding='utf-8')
            end = datetime(2025, 12, 1, 0, 0, 1, tzinfo=ZONE)
            media, report = scan(root, SINCE, end, ZONE, ZONE)
            self.assertEqual(len(media), 2)
            self.assertNotEqual(media[0].key, media[1].key)
            self.assertEqual(report['outside_period'], 1)


    def test_media_exclusion_provenance_and_conflicting_sender(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            messages = [
                {'id': 1, 'date': '2025-12-01', 'from_id': 'user1', 'file': 'absent.ogg', 'mime_type': 'audio/ogg'},
                {'id': 1, 'date': '2025-12-01', 'from_id': 'user2', 'file': 'absent.ogg', 'mime_type': 'audio/ogg'},
                {'id': 2, 'date': '2025-12-01', 'mime_type': 'application/pdf', 'file': 'fake.mp4'},
                {'id': 3, 'date': '2025-12-01', 'media_type': 'animation', 'file': 'fake.mp4'},
                {'id': 4, 'type': 'service', 'date': '2025-12-01'}]
            (root / 'result.json').write_text(json.dumps({'id': 4, 'messages': messages}), encoding='utf-8')
            media, report = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual(len(media), 2)
            self.assertEqual(report['conflicts'], 1)
            self.assertEqual({x.source['sender_id'] for x in media}, {'user1', 'user2'})
            self.assertEqual(media[0].source['structure'], 'single_chat')
            self.assertTrue(media[0].source['chat_key'].startswith('unknown:'))
            self.assertTrue(media[0].source['chat_key'].endswith(':4'))
            self.assertEqual(report['excluded_media'], 3)

    def test_symlinked_media_and_export_are_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'target.ogg').write_bytes(b'synthetic')
            try:
                (root / 'link.ogg').symlink_to(root / 'target.ogg')
            except OSError:
                self.skipTest('symlink creation unavailable')
            (root / 'result.json').write_text(json.dumps({'messages': [{'id': 1, 'date': '2025-12-01', 'file': 'link.ogg'}]}), encoding='utf-8')
            media, _ = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual(media[0].unavailable_reason, 'unsafe_path')

    def test_source_identity_is_independent_of_scan_root(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            export = root / 'nested'
            export.mkdir()
            (export / 'result.json').write_text(json.dumps({'messages': [{'id': 1, 'date': '2025-12-01', 'file': 'missing.ogg'}]}), encoding='utf-8')
            outer, _ = scan(root, SINCE, None, ZONE, ZONE)
            inner, _ = scan(export, SINCE, None, ZONE, ZONE)
            self.assertEqual(outer[0].key, inner[0].key)
            self.assertEqual(outer[0].source['source_id'], inner[0].source['source_id'])

    def test_unc_root_is_rejected_without_io(self):
        with self.assertRaisesRegex(ValueError, 'nonlocal_root'):
            scan(Path('\\\\server\\share'), SINCE, None, ZONE, ZONE)

    def test_peer_families_with_overlapping_ids_are_distinct(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            msg = {'id': 1, 'date': '2025-12-01', 'file': 'missing.ogg'}
            chats = [{'id': 42, 'type': kind, 'messages': [msg]} for kind in ('personal_chat', 'private_group', 'private_supergroup', 'public_channel', 'bot_chat', None)]
            (root / 'result.json').write_text(json.dumps({'chats': {'list': chats}}), encoding='utf-8')
            media, report = scan(root, SINCE, None, ZONE, ZONE)
            keys = {item.chat_key for item in media}
            self.assertTrue({'user:42', 'group:42', 'channel:42'} <= keys)
            self.assertEqual(len([key for key in keys if key.startswith('unknown:') and key.endswith(':42')]), 1)
            self.assertEqual(report['unverified_matches'], 2)
            self.assertEqual({item.source['chat_id'] for item in media}, {'42'})

    def test_inaccessible_child_is_counted_without_exposing_path(self):
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            def failing_walk(root, *, followlinks, onerror):
                onerror(PermissionError('private synthetic path'))
                return iter(())
            with patch('telegram_wrapped.discovery.os.walk', side_effect=failing_walk):
                media, report = scan(Path(tmp), SINCE, None, ZONE, ZONE)
            self.assertEqual(media, [])
            self.assertEqual(report['scan_errors'], 1)
            self.assertNotIn('private synthetic path', json.dumps(report))

    def test_missing_root_has_safe_error(self):
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, '^invalid_root$'):
                scan(Path(tmp) / 'missing', SINCE, None, ZONE, ZONE)

    def test_directory_junction_is_not_traversed(self):
        import os
        import subprocess
        if os.name != 'nt':
            self.skipTest('Windows junction test')
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / 'root'
            target = base / 'target'
            root.mkdir()
            target.mkdir()
            (target / 'result.json').write_text(json.dumps({'messages': []}), encoding='utf-8')
            link = root / 'junction'
            result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True, check=False)
            if result.returncode:
                self.skipTest('junction creation unavailable')
            try:
                media, report = scan(root, SINCE, None, ZONE, ZONE)
                self.assertEqual(media, [])
                self.assertEqual(report['sources_found'], 0)
                self.assertEqual(report['unsafe_paths'], 1)
                self.assertTrue((target / 'result.json').exists())
            finally:
                link.rmdir()

    def test_unknown_peer_ids_from_different_sources_do_not_merge(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for directory in ('a', 'b'):
                export = root / directory
                export.mkdir()
                (export / 'result.json').write_text(json.dumps({'id': 42, 'messages': [{'id': 1, 'date': '2025-12-01', 'file': 'missing.ogg'}]}), encoding='utf-8')
            media, report = scan(root, SINCE, None, ZONE, ZONE)
            self.assertEqual(len(media), 2)
            self.assertEqual(len({item.chat_key for item in media}), 2)
            self.assertEqual({item.source['chat_id'] for item in media}, {'42'})
            self.assertEqual(report['unverified_matches'], 0)
