import http.client
import json
import threading
import tempfile
import time
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import unittest

from telegram_wrapped.local_ui import LocalApplication, create_server


class LocalServerSecurityTests(unittest.TestCase):
    def test_comparison_evidence_rejects_cross_run_and_bad_indices(self):
        class Repository:
            def get_comparison(self, comparison_id): return {'metrics': {'j1': {'rows': [{'run_id': 'a' * 32, 'evidence': [{'account_id': 'local', 'chat_id': '5', 'message_id': '1'}]}]}}}
            def get_run(self, run_id): return {'account_namespace': 'local', 'chat_id': '5', 'source_version_id': 1}
            def get_message(self, source, message): raise AssertionError('must not read')
        self.app.repository = Repository()
        base = {'id': 'b' * 32, 'metric_id': 'j1', 'row': 0, 'run_id': 'c' * 32, 'offset': 0}
        self.assertIn('error', self.app.comparison_evidence(base))
        self.assertIn('error', self.app.comparison_evidence({**base, 'run_id': 'a' * 32, 'row': -1}))

    def test_comparison_evidence_reads_only_snapshot_source(self):
        from telegram_wrapped.analytics.models import Message, MessageKey
        class Repository:
            def get_comparison(self, comparison_id): return {'metrics': {'f4': {'rows': [{'run_id': 'a' * 32, 'candidates': [{'evidence': {'account_id': 'local', 'chat_id': '5', 'message_id': '1'}}]}]}}}
            def get_run(self, run_id): return {'account_namespace': 'local', 'chat_id': '5', 'source_version_id': 17}
            def get_message(self, source, message):
                assert (source, message) == (17, '1')
                return Message(key=MessageKey('local', '5', '1'), written_text='synthetic')
        self.app.repository = Repository()
        result = self.app.comparison_evidence({'id': 'b' * 32, 'metric_id': 'f4', 'row': 0, 'candidate': 0, 'run_id': 'a' * 32})
        self.assertEqual(result['message']['text'], 'synthetic')

    def test_postgres_slice_reuses_saved_snapshot_and_force_creates_new_one(self):
        from telegram_wrapped.local_ui import _encode_config
        from telegram_wrapped.analytics.models import AnalysisConfig
        class Repository:
            def __init__(self): self.saved = []; self.loads = 0
            def get_slice(self, run_id, author, month): return self.saved[-1] if self.saved else None
            def save_slice(self, run_id, author, month, metrics): self.saved.append(metrics)
            def load_messages(self, source_id): self.loads += 1; return []
        repository = Repository()
        self.app.repository = repository
        self.app.current_run = {'run_id': 'a' * 32, 'source_version_id': 1, 'analysis_config': _encode_config(AnalysisConfig()), 'lexical_snapshot': None, 'participants': []}
        for force in (False, False, True):
            self.assertTrue(self.app.start_slice({'month': '2026-01', 'force': force})['started'])
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating': time.sleep(.01)
            self.assertEqual(self.app.slice_state()['phase'], 'completed')
        self.assertEqual(repository.loads, 2)
        self.assertEqual(len(repository.saved), 2)

    def test_normal_entry_requires_database_before_creating_server(self):
        from telegram_wrapped import local_ui
        with patch.dict('os.environ', {'TW_DATABASE_URL': ''}), patch('sys.argv', ['local_ui']), patch.object(local_ui, 'create_server') as server:
            with self.assertRaises(SystemExit) as error:
                local_ui.main()
            self.assertIn('TW_DATABASE_URL', str(error.exception))
            server.assert_not_called()

    def test_recent_reactions_use_run_timezone_and_remain_separate_from_snapshot(self):
        from zoneinfo import ZoneInfo
        row = {'message_id': '1', 'timestamp': None, 'raw_json': json.dumps({'text': '',
            'reactions': [{'emoji': 'x', 'count': 5, 'recent': [
                {'from_id': '<script>actor</script>', 'date': '2026-01-01T12:00:00'},
                {'from_id': None}, {'from_id': 'u', 'date': '2026-01-01T12:00:00+03:00'}]},
                {'document_id': 'custom', 'count': None}]})}
        message = LocalApplication._display_message(row, ZoneInfo('UTC'))
        self.assertEqual(message['reactions'][0]['count'], 5)
        self.assertEqual(len(message['reactions'][0]['recent_events']), 3)
        self.assertEqual(message['reactions'][0]['recent_events'][0]['occurred_at'], '2026-01-01T12:00:00+00:00')
        self.assertIsNone(message['reactions'][0]['recent_events'][1]['occurred_at'])
        self.assertEqual(message['reactions'][0]['recent_events'][2]['occurred_at'], '2026-01-01T12:00:00+03:00')
        self.assertEqual(message['reactions'][1]['emoji'], 'custom')
    def test_safe_job_error_never_exposes_exception_details(self):
        from telegram_wrapped.local_ui import _safe_job_error
        cases = [(ValueError('Unsupported Telegram export structure'), 'unsupported_source'),
                 (ValueError('Source conflict in original message fields'), 'source_conflict'),
                 (sqlite3.DatabaseError('private /path message'), 'database_error'),
                 (ValueError('private /path message'), 'processing_error')]
        for error, expected in cases:
            code, message = _safe_job_error(error)
            self.assertEqual(code, expected)
            self.assertNotIn('private', message)
            self.assertNotIn('/path', message)

    def setUp(self):
        self.app = LocalApplication()
        self.server = create_server(self.app, 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        data = response.read()
        status = response.status
        conn.close()
        return status, data

    def test_health_reports_database_readiness_without_leaking_errors(self):
        class Repository:
            def _connect(self):
                raise RuntimeError('secret connection string')
        self.app.repository = Repository()
        status, body = self.request('GET', '/healthz', {'Host': f'127.0.0.1:{self.port}'})
        self.assertEqual(status, 503)
        self.assertNotIn(b'secret', body)
        self.app.repository = None
        self.assertEqual(self.request('GET', '/healthz', {'Host': f'127.0.0.1:{self.port}'})[0], 200)

    def test_container_source_selection_stays_inside_import_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'chat.json').write_text(json.dumps({'id': 5, 'messages': []}), encoding='utf-8')
            with patch.dict('os.environ', {'TW_IMPORT_ROOT': directory}):
                self.assertIn('source', self.app.select({'paths': ['chat.json']}))
                self.assertIn('error', self.app.select({'paths': ['../outside.json']}))

    def test_folder_selection_prefers_transcripts_and_uses_archive_media(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / 'archive'
            archive.mkdir()
            raw = {'id': 5, 'messages': []}
            (archive / 'result.json').write_text(json.dumps(raw), encoding='utf-8')
            enriched = {**raw, 'messages': [{'id': 1, 'type': 'message', 'local_asr': {'status': 'completed', 'text': 'synthetic'}}]}
            (archive / 'result.with-transcripts.json').write_text(json.dumps(enriched), encoding='utf-8')
            with patch.dict('os.environ', {'TW_IMPORT_ROOT': directory}):
                selected = self.app.select({'directory': 'archive'})
                self.assertEqual([source['filename'] for source in selected['sources']], ['result.with-transcripts.json'])
                self.assertEqual(self.app.media_roots[selected['source']['sha256']], archive)
                self.assertIn('error', self.app.select({'directory': '../outside'}))
                self.assertIn('error', self.app.select({'directory': ''}))
                self.assertEqual(self.app.media_root, archive)

    def test_windows_picker_returns_only_confirmed_relative_folder(self):
        from telegram_wrapped.windows_picker import create_picker_server

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'imports'
            archive = root / 'archive'
            archive.mkdir(parents=True)
            with create_picker_server(root, self.port, port=0) as picker:
                thread = threading.Thread(target=picker.serve_forever, daemon=True)
                thread.start()
                try:
                    origin = f'http://127.0.0.1:{self.port}'
                    headers = {'Origin': origin, 'X-TW-Folder-Picker': '1'}
                    with patch('telegram_wrapped.windows_picker._pick_folder', side_effect=[str(archive), '', directory]) as dialog:
                        for request_headers, status, expected in (
                            ({**headers, 'Origin': 'http://example.invalid'}, 403, None),
                            (headers, 200, {'directory': 'archive'}),
                            (headers, 200, {'cancelled': True}),
                            (headers, 400, None),
                        ):
                            with closing(http.client.HTTPConnection('127.0.0.1', picker.server_port, timeout=5)) as connection:
                                connection.request('POST', '/pick', headers=request_headers)
                                with connection.getresponse() as response:
                                    self.assertEqual(response.status, status)
                                    body = response.read()
                                    if expected is not None:
                                        self.assertEqual(json.loads(body), expected)
                        self.assertEqual(dialog.call_count, 3)
                finally:
                    picker.shutdown()
                    thread.join()

    def test_postgres_history_and_open_use_repository(self):
        class Repository:
            def list_runs(self, **kwargs):
                from datetime import datetime, timezone
                return [{'id': 'a' * 32, 'created_at': datetime(2026, 1, 1, tzinfo=timezone.utc)}]
            def get_run(self, run_id):
                from telegram_wrapped.analytics.registry import METRIC_DEFINITIONS
                return {'run_id': run_id, 'metrics': {key: {} for key in METRIC_DEFINITIONS}}
            def get_calendar(self, run_id):
                return None
            def comparison_for_run(self, run_id):
                return None
        self.app.repository = Repository()
        self.assertEqual(self.app.history()[0]['id'], 'a' * 32)
        self.assertTrue(self.app.open_run({'run_id': 'a' * 32})['opened'])

    def test_comparison_uses_saved_runs_and_persists_snapshot(self):
        class Repository:
            saved = None
            def get_run(self, run_id):
                return {'run_id': run_id, 'chat_id': run_id}
            def get_features(self, run_id):
                return {'schema_version': 1}
            def save_comparison(self, snapshot):
                self.saved = snapshot
                return snapshot['id']
        self.app.repository = Repository()
        result = self.app.compare({'run_ids': ['a' * 32, 'b' * 32]})
        self.assertEqual(result['snapshot']['status'], 'unavailable')
        self.assertEqual(len(result['snapshot']['exclusions']), 2)
        self.assertEqual(self.app.repository.saved, result['snapshot'])

    def test_container_media_root_is_confined(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'media').mkdir()
            with patch.dict('os.environ', {'TW_IMPORT_ROOT': directory}):
                self.assertTrue(self.app.select_media_root({'directory': 'media'})['selected'])
                self.assertIn('error', self.app.select_media_root({'directory': '../outside'}))

    def test_container_accepts_published_local_port_but_rejects_other_hosts(self):
        with patch.dict('os.environ', {'TW_BIND_HOST': '0.0.0.0'}):
            self.assertEqual(self.request('GET', '/', {'Host': '127.0.0.1:54321'})[0], 200)
            self.assertEqual(self.request('GET', '/', {'Host': 'attacker.example:54321'})[0], 403)
            self.assertEqual(self.request('POST', '/api/cancel', {'Host': 'localhost:54321', 'Origin': 'http://evil.example', 'Content-Type': 'application/json'}, '{}')[0], 403)

    def test_comparison_rejects_unconfirmed_friend_mapping_and_invalid_rules(self):
        class Repository:
            def get_run(self, run_id): return {'run_id': run_id, 'chat_id': run_id}
            def get_features(self, run_id): return {'schema_version': 1}
            def save_comparison(self, snapshot): return snapshot['id']
        self.app.repository = Repository()
        ids = ['a' * 32, 'b' * 32]
        self.assertIn('error', self.app.compare({'run_ids': ids, 'friend_mappings': {ids[0]: {'key': 'friend', 'confirmed': False}}}))
        self.assertIn('error', self.app.compare({'run_ids': ids, 'rules': {'min_responses': -1}}))

    def test_comparison_normalizes_bare_confirmed_friend_id_within_account(self):
        from test_comparison import entry

        first, second = 'a' * 32, 'b' * 32
        entries = {first: entry(first, '1', 10), second: entry(second, '2', 20)}
        entries[second]['run']['participants'] = []

        class Repository:
            def get_run(self, run_id): return entries[run_id]['run']
            def get_features(self, run_id): return entries[run_id]['features']
            def save_comparison(self, snapshot): return snapshot['id']

        self.app.repository = Repository()
        for key in ['friend-1', 'acct:friend-1']:
            result = self.app.compare({'run_ids': [first, second], 'friend_mappings': {second: {'key': key, 'confirmed': True}}})
            self.assertEqual(result['snapshot']['exclusions'][0]['reason'], 'duplicate_counterpart')
        foreign = self.app.compare({'run_ids': [first, second], 'friend_mappings': {second: {'key': 'other:friend-1', 'confirmed': True}}})
        self.assertIn('error', foreign)

    def test_rejects_rebinding_host(self):
        status, _ = self.request('GET', '/', {'Host': f'attacker.example:{self.port}'})
        self.assertEqual(status, 403)

    def test_asr_coverage_is_saved_and_recomputed_on_cache_hit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            rows = [
                {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00', 'from_id': 'u1', 'text': '', 'media_type': 'voice_message', 'duration_seconds': 12, 'local_asr': {'status': 'completed', 'text': 'spoken'}},
                {'id': 2, 'type': 'message', 'date': '2026-01-02T12:01:00', 'from_id': 'u1', 'text': '', 'media_type': 'video_message', 'local_asr': {'status': 'failed'}},
                {'id': 3, 'type': 'message', 'date': '2026-01-02T12:02:00', 'from_id': 'u2', 'text': '', 'media_type': 'video'},
                {'id': 4, 'type': 'message', 'date': '2027-01-02T12:02:00', 'from_id': 'u2', 'text': '', 'media_type': 'audio'},
            ]
            source.write_text(json.dumps({'id': 5, 'messages': rows}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                for expected_hit in (False, True):
                    self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'u1'})['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'): time.sleep(.05)
                    state = self.app.state()
                    self.assertEqual(state['job']['phase'], 'completed')
                    self.assertEqual(state['job']['cache_hit'], expected_hit)
                    coverage = state['result']['asr_coverage']
                    self.assertEqual(coverage['status'], 'partial')
                    self.assertEqual(coverage['total']['eligible'], 3)
                    self.assertEqual(coverage['total']['completed'], 1)
                    self.assertEqual(coverage['total']['failed'], 1)
                    self.assertEqual(coverage['total']['missing'], 1)
                    self.assertEqual(coverage['total']['unknown_duration_count'], 2)
                    self.assertEqual(coverage['by_sender']['u1']['eligible'], 2)
                history = self.app.history()
                self.assertTrue(self.app.open_run({'run_id': history[0]['id']})['opened'])
                self.assertEqual(self.app.state()['result']['asr_coverage']['total']['eligible'], 3)
                output = json.loads(next((root / 'output').glob('*.json')).read_text(encoding='utf-8'))
                self.assertEqual(output['asr_coverage']['total']['eligible'], 3)

    def test_job_elapsed_uses_measured_time_and_freezes(self):
        self.app.job = {'phase': 'calculating', 'started': 100.0, '_started_clock': 100.0, 'records': 7}
        with patch('telegram_wrapped.local_ui.time.monotonic', return_value=112.5):
            state = self.app.state()['job']
        self.assertEqual(state['elapsed_seconds'], 12.5)
        self.assertEqual(state['records'], 7)
        self.assertNotIn('eta_seconds', state)
        self.app.job.update(phase='completed', finished=115.0, _finished_clock=115.0)
        with patch('telegram_wrapped.local_ui.time.monotonic', return_value=500.0):
            self.assertEqual(self.app.state()['job']['elapsed_seconds'], 15.0)
        self.app.job = {'phase': 'idle'}
        self.assertNotIn('elapsed_seconds', self.app.state()['job'])

    def test_catalog_methodologies_are_bound_to_exact_ids(self):
        catalog = self.app.catalog
        self.assertIn('физических', catalog['a1']['definition'])
        self.assertIn('24 часов', catalog['b1']['definition'])
        self.assertNotEqual(catalog['a1']['definition'], catalog['b1']['definition'])
        self.assertEqual(set(catalog), set(__import__('telegram_wrapped.analytics.registry', fromlist=['METRIC_DEFINITIONS']).METRIC_DEFINITIONS))

    def test_historical_methodology_prefers_stored_snapshot(self):
        script = (Path(__file__).resolve().parents[1] / 'src' / 'telegram_wrapped' / 'ui' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('original.definition', script)
        self.assertIn('original.name', script)

    def test_normative_document_snapshot_versions_and_missing(self):
        from telegram_wrapped.local_ui import _normative_documents
        with tempfile.TemporaryDirectory() as directory, patch('telegram_wrapped.local_ui._PROJECT', Path(directory)):
            (Path(directory) / 'METRICS_CATALOG.md').write_text('Версия 7.4\n', encoding='utf-8')
            metadata = _normative_documents()
            self.assertEqual(metadata['METRICS_CATALOG.md']['version'], '7.4')
            self.assertEqual(len(metadata['METRICS_CATALOG.md']['sha256']), 64)
            self.assertIsNone(metadata['METRICS_DEFINITIONS.md']['sha256'])

    def test_private_analysis_config_roundtrip_with_coverage(self):
        from datetime import datetime
        from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow
        from telegram_wrapped.local_ui import _encode_config, _decode_config
        start = datetime.fromisoformat('2026-01-01T00:00:00+03:00')
        original = AnalysisConfig(owner_id='synthetic', mode='spoken', gap_seconds=120,
            long_gap_seconds=500, chat_coverage={(None, '5'): CoverageWindow(start=start, end=None, source=None, complete=False)})
        stored = _encode_config(original)
        recovered = _decode_config(json.loads(json.dumps(stored)))
        self.assertEqual(recovered, original)
        self.assertIsNone(stored['chat_coverage'][0]['end'])
        stored['schema_version'] = 999
        with self.assertRaises(ValueError):
            _decode_config(stored)

    def test_slice_cache_hit_rejects_source_changed_during_cache_read(self):
        from telegram_wrapped.analytics.models import AnalysisConfig
        from telegram_wrapped.core.sources import inspect_source
        from telegram_wrapped.local_ui import _encode_config, _slice_in_process
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic'}]}), encoding='utf-8')
            info = inspect_source(source)
            class Connection:
                payload = None
                def send(self, value): self.payload = value
                def close(self): pass
            connection = Connection()
            def cache_hit(*args):
                source.write_text(json.dumps({'id': 5, 'messages': []}), encoding='utf-8')
                return {'synthetic': 'cached'}
            with patch('telegram_wrapped.local_ui.load_cached_metrics', side_effect=cache_hit):
                _slice_in_process(connection, str(source), None, info, None, '5', None,
                    _encode_config(AnalysisConfig(owner_id='user1')), 'user1', None, False, str(root / 'cache'), None)
            self.assertEqual(connection.payload[0], 'error')

    def test_favicon_request_has_no_missing_resource_error(self):
        status, body = self.request('GET', '/favicon.ico', {'Host': f'127.0.0.1:{self.port}'})
        self.assertEqual(status, 204)
        self.assertEqual(body, b'')

    def test_state_change_requires_same_origin_and_secret(self):
        payload = json.dumps({}).encode()
        base = {'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json'}
        self.assertEqual(self.request('POST', '/api/select', base, payload)[0], 403)
        hostile = {**base, 'Origin': 'https://attacker.example', 'X-Session-Token': self.app.token}
        self.assertEqual(self.request('POST', '/api/select', hostile, payload)[0], 403)
        self.assertEqual(self.request('POST', '/api/export', hostile, payload)[0], 403)
        self.assertEqual(self.request('POST', '/api/slice', hostile, payload)[0], 403)
        self.assertEqual(self.request('POST', '/api/dictionary', hostile, payload)[0], 403)
        self.assertEqual(self.request('POST', '/api/candidates/select', hostile, payload)[0], 403)

    def test_rejected_request_with_delayed_body_returns_403(self):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        connection.putrequest('POST', '/api/slice', skip_host=True)
        connection.putheader('Host', f'127.0.0.1:{self.port}')
        connection.putheader('Origin', 'https://attacker.example')
        connection.putheader('X-Session-Token', self.app.token)
        connection.putheader('Content-Type', 'application/json')
        connection.putheader('Content-Length', '2')
        connection.endheaders()
        time.sleep(.05)
        connection.send(b'{}')
        response = connection.getresponse()
        self.assertEqual(response.status, 403)
        response.read()
        connection.close()

    def test_export_selected_folder_and_share(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.app.current_run = {'metrics': {'a1': {'value': 3, 'status': 'partial'},
                'f1': {'value': {'private': 2}, 'status': 'partial'}}, 'owner_id': 'synthetic-owner'}
            with patch('telegram_wrapped.local_ui._pick_folder', return_value=''):
                self.assertTrue(self.app.export({'share': False})['cancelled'])
            with patch('telegram_wrapped.local_ui._pick_folder', return_value=str(folder)):
                normal = self.app.export({'share': False})
                shared = self.app.export({'share': True})
                self.assertEqual(len(normal['files']), 2)
                self.assertEqual(len(shared['files']), 2)
                self.assertEqual(len(list(folder.glob('*.json'))), 2)
                self.assertEqual(len(list(folder.glob('*.html'))), 2)
                report = json.loads((folder / shared['files'][0]).read_text(encoding='utf-8'))
                self.assertNotIn('synthetic-owner', json.dumps(report))
                self.assertIsNone(report['metrics']['f1']['value'])
                self.assertIn('error', self.app.export({'share': 'false'}))
                host = f'127.0.0.1:{self.port}'
                headers = {'Host': host, 'Content-Type': 'application/json',
                    'Origin': f'http://{host}', 'X-Session-Token': self.app.token}
                status, body = self.request('POST', '/api/export', headers, b'{"share":true}')
                self.assertEqual(status, 200)
                self.assertEqual(len(json.loads(body)['files']), 2)

    def test_draft_is_chat_scoped_and_survives_reopening(self):
        with tempfile.TemporaryDirectory() as directory, patch('telegram_wrapped.local_ui._PROJECT', Path(directory)):
            self.app.current_run = {'chat_id': '5', 'source': {'sha256': 'a' * 64}, 'metrics': {'a1': {'status': 'partial'}, 'b1': {'status': 'computed'}}}
            self.assertEqual(self.app.draft({'action': 'get'})['items'], [])
            self.assertIn('error', self.app.draft({'action': 'add', 'metric_id': 'i1'}))
            self.assertEqual(self.app.draft({'action': 'add', 'metric_id': 'a1'})['items'][0]['metric_id'], 'a1')
            self.app.draft({'action': 'add', 'metric_id': 'b1'})
            self.app.draft({'action': 'note', 'metric_id': 'a1', 'note': 'synthetic note'})
            self.assertEqual(self.app.draft({'action': 'move', 'metric_id': 'a1', 'direction': 'down'})['items'][1]['note'], 'synthetic note')
            reopened = LocalApplication()
            reopened.current_run = self.app.current_run
            self.assertEqual(reopened.draft({'action': 'get'})['items'][1]['metric_id'], 'a1')
            self.assertEqual(len(reopened.draft({'action': 'remove', 'metric_id': 'a1'})['items']), 1)
            reopened.current_run = {'chat_id': '6', 'source': {'sha256': 'a' * 64}, 'metrics': self.app.current_run['metrics']}
            self.assertEqual(reopened.draft({'action': 'get'})['items'], [])
            reopened.current_run = {'chat_id': '5', 'source': {'sha256': 'b' * 64}, 'metrics': self.app.current_run['metrics']}
            self.assertEqual(reopened.draft({'action': 'get'})['items'], [])

    def test_legacy_draft_is_not_overwritten(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory, patch('telegram_wrapped.local_ui._PROJECT', Path(directory)):
            folder = Path(directory) / 'data_local' / 'drafts'
            folder.mkdir(parents=True)
            key = hashlib.sha256(json.dumps([None, '5'], ensure_ascii=False).encode('utf-8')).hexdigest()
            old = folder / (key + '.json')
            old.write_text('legacy private data', encoding='utf-8')
            self.app.current_run = {'chat_id': '5', 'source': {'sha256': 'a' * 64}, 'metrics': {'a1': {'status': 'partial'}}}
            self.assertIn('error', self.app.draft({'action': 'add', 'metric_id': 'a1'}))
            self.assertEqual(old.read_text(encoding='utf-8'), 'legacy private data')

    def test_favorites_are_independent_of_draft_and_reject_a_stale_scope(self):
        with tempfile.TemporaryDirectory() as directory, patch('telegram_wrapped.local_ui._PROJECT', Path(directory)):
            run = {'chat_id': '5', 'source': {'sha256': 'a' * 64}, 'metrics': {'a1': {'status': 'partial'}}}
            self.app.current_run = run
            self.app.draft({'action': 'add', 'metric_id': 'a1'})
            draft_file, = (Path(directory) / 'data_local' / 'drafts').glob('*.json')
            old = json.loads(draft_file.read_text(encoding='utf-8'))
            old.pop('favorites')
            draft_file.write_text(json.dumps(old), encoding='utf-8')
            opened = self.app.draft({'action': 'get'})
            self.assertEqual(opened['favorites'], [])
            mark = {'action': 'favorite', 'metric_id': 'a1', 'selected': True, 'scope': opened['scope']}
            self.assertEqual(self.app.draft(mark)['favorites'], ['a1'])
            self.assertEqual(self.app.draft(mark)['items'], opened['items'])
            self.app.draft({'action': 'remove', 'metric_id': 'a1'})
            reopened = LocalApplication()
            reopened.current_run = run
            self.assertEqual(reopened.draft({'action': 'get'})['favorites'], ['a1'])
            reopened.current_run = {**run, 'source': {'sha256': 'b' * 64}}
            self.assertIn('error', reopened.draft(mark))
            self.assertEqual(reopened.draft({'action': 'get'})['favorites'], [])
            reopened.current_run = run
            self.assertEqual(reopened.draft({**mark, 'selected': False})['favorites'], [])

    def test_drafts_remain_separate_after_sequential_chats_in_one_account(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'account.json'
            source.write_text(json.dumps({'chats': {'list': [
                {'id': i, 'messages': [{'id': 1, 'type': 'message',
                 'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic'}]}
                for i in (5, 6)]}}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                def calculate(chat):
                    self.assertTrue(self.app.start({'chat_id': chat, 'owner_id': 'user1'})['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                        time.sleep(.05)
                    self.assertEqual(self.app.state()['job']['phase'], 'completed')
                calculate('5')
                self.app.draft({'action': 'add', 'metric_id': 'a1'})
                self.assertEqual(len(self.app.draft({'action': 'get'})['items']), 1)
                calculate('6')
                self.assertEqual(self.app.draft({'action': 'get'})['items'], [])
                calculate('5')
                self.assertEqual(self.app.draft({'action': 'get'})['items'][0]['metric_id'], 'a1')

    def test_draft_post_requires_token(self):
        host = f'127.0.0.1:{self.port}'
        headers = {'Host': host, 'Content-Type': 'application/json', 'Origin': f'http://{host}'}
        self.assertEqual(self.request('POST', '/api/draft', headers, b'{"action":"get"}')[0], 403)

    def test_candidate_discovery_requires_explicit_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw, enriched = root / 'raw.json', root / 'enriched.json'
            message = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
            raw.write_text(json.dumps({'id': 5, 'messages': [message]}), encoding='utf-8')
            enriched.write_text(json.dumps({'id': 5, 'messages': [{**message, 'local_asr': {'status': 'completed', 'text': 'synthetic speech'}}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(raw)):
                self.app.select()
                self.assertTrue(self.app.find_candidates({'chat_id': '5'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.candidate_state()['phase'] == 'searching':
                    time.sleep(.05)
                state = self.app.candidate_state()
                self.assertEqual(state['phase'], 'completed')
                self.assertEqual(len(state['candidates']), 1)
                self.assertIsNone(self.app.pair_path)
                self.assertIn('error', self.app.choose_candidate({'id': '../enriched.json'}))
                self.assertIn('error', self.app.choose_candidate({'id': state['candidates'][0]['id'], 'chat_id': 'different'}))
                self.assertTrue(self.app.choose_candidate({'id': state['candidates'][0]['id'], 'chat_id': '5'})['selected'])
                self.assertEqual(self.app.pair_path, str(enriched))
                enriched.write_text('{}', encoding='utf-8')
                self.assertIn('error', self.app.choose_candidate({'id': state['candidates'][0]['id'], 'chat_id': '5'}))

    def test_conflicting_candidate_token_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00', 'from_id': 'u', 'text': 'raw', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
            raw, enriched = root / 'raw.json', root / 'enriched.json'
            raw.write_text(json.dumps({'id': 5, 'messages': [row]}), encoding='utf-8')
            enriched.write_text(json.dumps({'id': 5, 'messages': [{**row, 'text': 'different', 'local_asr': {'status': 'completed', 'text': 'x'}}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._pick_file', return_value=str(raw)):
                self.app.select()
                self.app.find_candidates({'chat_id': '5'})
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and self.app.candidate_state()['phase'] == 'searching': time.sleep(.01)
                item = self.app.candidate_state()['candidates'][0]
                self.assertEqual(item['status'], 'conflict')
                self.assertIn('error', self.app.choose_candidate({'id': item['id'], 'chat_id': '5'}))

    def test_full_account_pair_uses_selected_chat_asr_in_both_orders(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00', 'from_id': 'u', 'text': 'synthetic', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
            raw = {'chats': {'list': [{'id': 5, 'messages': [row]}, {'id': 6, 'messages': [{**row, 'local_asr': {'status': 'completed', 'text': 'other'}}]}]}}
            enriched = {'chats': {'list': [{'id': 5, 'messages': [{**row, 'local_asr': {'status': 'completed', 'text': 'voice'}}]}, {'id': 6, 'messages': raw['chats']['list'][1]['messages']}]}}
            paths = [root / 'raw.json', root / 'enriched.json']
            for path, obj in zip(paths, (raw, enriched)): path.write_text(json.dumps(obj), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                for first, second in (paths, paths[::-1]):
                    with patch('telegram_wrapped.local_ui._pick_file', return_value=str(first)): self.app.select()
                    with patch('telegram_wrapped.local_ui._pick_file', return_value=str(second)): self.app.select_pair()
                    self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'u'})['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'): time.sleep(.05)
                    self.assertEqual(self.app.state()['job']['phase'], 'completed')

    def test_stale_candidate_search_cannot_replace_new_search(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic'}]}), encoding='utf-8')
            entered, release, old_finished = threading.Event(), threading.Event(), threading.Event()
            counter = []
            def discover(*args, **kwargs):
                counter.append(1)
                if len(counter) == 1:
                    entered.set()
                    release.wait(5)
                    old_finished.set()
                    label = 'stale.json'
                else:
                    label = 'current.json'
                return {'candidates': [{'filename': label, 'sha256': 'a' * 64, 'status': 'matching',
                    'message_count': 1, 'asr_present': 1}], 'truncated': False, 'skipped_oversized': 0}
            with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)), patch('telegram_wrapped.local_ui.discover_candidates', side_effect=discover):
                self.app.select()
                self.app.find_candidates({'chat_id': '5'})
                self.assertTrue(entered.wait(5))
                self.app.select()
                self.assertTrue(self.app.find_candidates({'chat_id': '5'})['started'])
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and self.app.candidate_state()['phase'] == 'searching':
                    time.sleep(.01)
                self.assertEqual(self.app.candidate_state()['candidates'][0]['filename'], 'current.json')
                release.set()
                self.assertTrue(old_finished.wait(5))
                time.sleep(.1)
                self.assertEqual(self.app.candidate_state()['candidates'][0]['filename'], 'current.json')

    def test_local_dictionary_selection_snapshot_and_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'dictionary.json'
            path.write_text(json.dumps({'person_aliases': {'synthetic alias': 'synthetic person'}}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._pick_file', return_value=str(path)):
                self.assertTrue(self.app.select_dictionary()['selected'])
                saved = self.app.dictionary_snapshot
                path.write_text('{bad', encoding='utf-8')
                self.assertIn('error', self.app.select_dictionary())
                self.assertEqual(self.app.dictionary_snapshot, saved)
                self.assertIn('synthetic alias', json.dumps(saved))
                self.assertTrue(self.app.clear_dictionary()['cleared'])
                self.assertIsNone(self.app.dictionary_snapshot)

    def test_dictionary_snapshot_drives_analysis_cache_and_slices(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, dictionary = root / 'source.json', root / 'dictionary.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'Alice'}]}), encoding='utf-8')
            dictionary.write_text(json.dumps({'person_aliases': {'Alice': 'PERSON_PRIVATE_MARKER'}}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                    self.app.select()
                def calculate():
                    self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'user1'})['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                        time.sleep(.05)
                    self.assertEqual(self.app.state()['job']['phase'], 'completed')
                    return self.app.state()
                without = calculate()
                self.assertEqual(without['result']['metrics']['f10']['status'], 'unavailable')
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(dictionary)):
                    self.assertTrue(self.app.select_dictionary()['selected'])
                dictionary.write_text('{changed after selection', encoding='utf-8')
                with_dict = calculate()
                self.assertFalse(with_dict['job']['cache_hit'])
                self.assertNotEqual(with_dict['result']['metrics']['f10']['status'], 'unavailable')
                self.assertTrue(calculate()['job']['cache_hit'])
                self.assertIn('PERSON_PRIVATE_MARKER', json.dumps(self.app.current_run['lexical_snapshot']))
                exported = json.loads(sorted((root / 'output').glob('*.json'))[-1].read_text(encoding='utf-8'))
                self.assertNotIn('lexical_snapshot', exported)
                self.assertTrue(self.app.start_slice({'author_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating':
                    time.sleep(.05)
                self.assertEqual(self.app.slice_state()['phase'], 'completed')
                self.assertEqual(self.app.slice_state()['metrics']['a1']['value'], 1)
                original = self.app.current_run
                missing = dict(original)
                missing.pop('lexical_snapshot')
                self.app.current_run = missing
                self.assertIn('error', self.app.start_slice({'author_id': 'user1'}))
                damaged = json.loads(json.dumps(original))
                damaged['lexical_snapshot']['options']['person_aliases']['Alice'] = 'tampered'
                self.app.current_run = damaged
                self.assertIn('error', self.app.start_slice({'author_id': 'user1'}))
                self.app.current_run = original

    def test_manual_exports_never_include_dictionary_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, dictionary = root / 'source.json', root / 'dictionary.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'hello'}]}), encoding='utf-8')
            dictionary.write_text(json.dumps({'person_aliases': {'UnmatchedAlias': 'SECRET_SYNTHETIC_MARKER'}}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)): self.app.select()
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(dictionary)): self.assertTrue(self.app.select_dictionary()['selected'])
                self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'): time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'completed')
                for reopen in (False, True):
                    if reopen: self.assertTrue(self.app.open_run({'run_id': self.app.history()[0]['id']})['opened'])
                    with patch('telegram_wrapped.local_ui._pick_folder', return_value=str(root)):
                        exported = self.app.export({'share': False})
                    self.assertEqual(len(exported['files']), 2)
                    for filename in exported['files']:
                        text = (root / filename).read_text(encoding='utf-8')
                        self.assertNotIn('SECRET_SYNTHETIC_MARKER', text)
                        self.assertNotIn('UnmatchedAlias', text)
                        self.assertNotIn('lexical_snapshot', text)
                        self.assertNotIn('analysis_config', text)
                        if filename.endswith('.json'):
                            self.assertEqual(json.loads(text)['metrics']['a1']['value'], 1)

    def test_synthetic_source_to_saved_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / 'source.json'
            fixture.write_text(json.dumps({'id': 5, 'name': 'Synthetic', 'type': 'personal_chat',
                'messages': [{'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00',
                              'from': 'Alice', 'from_id': 'user1', 'text': 'hello'}]}), encoding='utf-8')
            host = f'127.0.0.1:{self.port}'
            headers = {'Host': host, 'Content-Type': 'application/json',
                       'Origin': f'http://{host}', 'X-Session-Token': self.app.token}
            with patch('telegram_wrapped.local_ui._pick_file', return_value=str(fixture)), \
                 patch('telegram_wrapped.local_ui._PROJECT', root):
                status, raw = self.request('POST', '/api/select', headers, b'{}')
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(raw)['source']['chats'][0]['message_count'], 1)
                payload = json.dumps({'chat_id': '5', 'owner_id': 'user1', 'mode': 'written'}).encode()
                self.assertTrue(json.loads(self.request('POST', '/api/start', headers, payload)[1])['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    state = json.loads(self.request('GET', '/api/state', {'Host': host})[1])
                    if state['job']['phase'] in ('failed', 'completed'):
                        break
                    time.sleep(.05)
                self.assertEqual(state['job']['phase'], 'completed', state['job'])
                self.assertEqual(len(state['result']['metrics']), 134)
                self.assertEqual(len(list((root / 'output').glob('*.json'))), 1)
                self.assertEqual(len(list((root / 'output').glob('*.html'))), 1)
                self.assertTrue((root / 'data_local' / 'core.sqlite3').exists())
                history = json.loads(self.request('GET', '/api/history', {'Host': host})[1])['runs']
                self.assertEqual(len(history), 1)
                private_run = json.loads(next((root / 'data_local' / 'runs').glob('*.json')).read_text(encoding='utf-8'))
                self.assertEqual(private_run['analysis_config']['schema_version'], 1)
                portable = json.loads(next((root / 'output').glob('*.json')).read_text(encoding='utf-8'))
                import jsonschema
                schema_path = Path(__file__).resolve().parents[1] / 'docs' / 'core' / 'result.schema.json'
                schema = json.loads(schema_path.read_text(encoding='utf-8'))
                jsonschema.Draft202012Validator.check_schema(schema)
                jsonschema.Draft202012Validator(schema).validate(portable)
                self.assertNotIn('analysis_config', portable)
                self.assertEqual(private_run['source_manifest'], portable['source_manifest'])
                self.assertEqual(portable['source_manifest']['sources'][0]['account_namespace'], 'local')
                self.assertEqual(portable['source_manifest']['sources'][0]['role'], 'unknown')
                self.assertNotIn(str(root), json.dumps(portable['source_manifest']))
                self.assertEqual(portable['run_id'], private_run['run_id'])
                self.assertEqual(portable['account_namespace'], 'local')
                self.assertIsNone(portable['coverage_declaration'])
                self.assertTrue(portable['period']['end_exclusive'])
                self.assertEqual(sum(portable['status_counts'].values()), 134)
                self.assertEqual(portable['errors'], [])
                before = state['result']['metrics']
                self.app.catalog['a1']['name'] = 'current changed name'
                self.app.catalog['a1']['definition'] = 'current changed formula'
                opened = self.request('POST', '/api/open', headers, json.dumps({'run_id': history[0]['id']}).encode())
                self.assertTrue(json.loads(opened[1])['opened'])
                self.assertEqual(len(self.app.state()['result']['metrics']), 134)
                self.assertEqual(self.app.state()['result']['metrics'], before)
                self.assertNotEqual(self.app.state()['result']['metrics']['a1']['name'], self.app.catalog['a1']['name'])
                self.assertNotEqual(self.app.state()['result']['metrics']['a1']['definition'], self.app.catalog['a1']['definition'])
                original = self.app.current_run
                old = dict(original)
                old.pop('analysis_config', None)
                self.app.current_run = old
                self.assertIn('error', self.app.start_slice({'author_id': 'user1'}))
                self.app.current_run = original
                self.assertTrue(self.app.start_slice({'author_id': 'user1'})['started'])
                slice_deadline = time.monotonic() + 20
                while time.monotonic() < slice_deadline and self.app.slice_state()['phase'] == 'calculating':
                    time.sleep(.05)
                sliced = self.app.slice_state()
                self.assertEqual(sliced['phase'], 'completed', sliced)
                self.assertEqual(sliced['metrics']['a1']['value'], 1)
                self.assertEqual(sliced['metrics']['b2']['status'], 'not_applicable')
                self.assertFalse(sliced['cache_hit'])
                self.assertIs(self.app.current_run, original)
                def slice_again(params):
                    self.assertTrue(self.app.start_slice(params)['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating':
                        time.sleep(.05)
                    state = self.app.slice_state()
                    self.assertEqual(state['phase'], 'completed', state)
                    return state
                self.assertTrue(slice_again({'author_id': 'user1'})['cache_hit'])
                self.assertFalse(slice_again({'author_id': 'user1', 'force': True})['cache_hit'])
                self.assertFalse(slice_again({'author_id': 'user1', 'month': '2026-01'})['cache_hit'])
                cache_entries = list((root / 'data_local' / 'slice_cache').glob('*.json'))
                self.assertGreaterEqual(len(cache_entries), 2)
                for cache_entry in cache_entries:
                    cache_entry.write_text('{broken', encoding='utf-8')
                self.assertFalse(slice_again({'author_id': 'user1'})['cache_hit'])
                utc_config = dict(original['analysis_config'])
                utc_config['timezone'] = 'UTC'
                utc_config['period_start'] = '2025-12-01T00:00:00+00:00'
                utc_config['period_end'] = '2027-01-01T00:00:00+00:00'
                self.app.current_run = {**original, 'analysis_config': utc_config}
                self.assertFalse(slice_again({'author_id': 'user1'})['cache_hit'])
                self.assertTrue(slice_again({'author_id': 'user1'})['cache_hit'])
                self.app.current_run = original
                saved_path = self.app.path
                self.app.path = str(root / 'missing.json')
                self.assertIn('error', self.app.start_slice({'author_id': 'user1'}))
                self.app.path = saved_path
                fixture.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                    'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'changed'}]}), encoding='utf-8')
                self.assertTrue(self.app.start_slice({'author_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating':
                    time.sleep(.05)
                self.assertEqual(self.app.slice_state()['phase'], 'unavailable')
                self.assertIs(self.app.current_run, original)
                evidence = json.loads(self.request('POST', '/api/evidence', headers,
                    json.dumps({'metric_id': 'b2', 'offset': 0}).encode())[1])
                self.assertEqual(evidence['message']['text'], 'hello')
                self.assertEqual(evidence['total'], 1)
                self.assertIn('error', json.loads(self.request('POST', '/api/evidence', headers,
                    json.dumps({'metric_id': 'b2', 'offset': -1}).encode())[1]))
                fresh_app = LocalApplication()
                self.assertTrue(fresh_app.open_run({'run_id': history[0]['id']})['opened'])
                self.assertEqual(len(fresh_app.state()['result']['metrics']), 134)
                self.assertIn('error', json.loads(self.request('POST', '/api/open', headers,
                    json.dumps({'run_id': '../../source.json'}).encode())[1]))

    def test_pair_is_analyzed_when_original_records_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00',
                   'from': 'Alice', 'from_id': 'user1', 'text': 'hello', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
            raw, enriched = root / 'raw.json', root / 'enriched.json'
            raw.write_text(json.dumps({'id': 5, 'messages': [row]}), encoding='utf-8')
            enriched.write_text(json.dumps({'id': 5, 'messages': [{**row,
                'local_asr': {'status': 'completed', 'text': 'speech'}}]}), encoding='utf-8')
            host = f'127.0.0.1:{self.port}'
            headers = {'Host': host, 'Content-Type': 'application/json',
                       'Origin': f'http://{host}', 'X-Session-Token': self.app.token}
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(raw)):
                    self.request('POST', '/api/select', headers, b'{}')
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(enriched)):
                    selected = json.loads(self.request('POST', '/api/select-pair', headers, b'{}')[1])
                    self.assertIn('source', selected)
                payload = json.dumps({'chat_id': '5', 'owner_id': 'user1', 'mode': 'combined',
                                      'timezone': 'Europe/Moscow',
                                      'period_start': '2025-12-01T00:00:00+03:00',
                                      'period_end': '2026-01-01T00:00:00+03:00'}).encode()
                self.assertTrue(json.loads(self.request('POST', '/api/start', headers, payload)[1])['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    state = json.loads(self.request('GET', '/api/state', {'Host': host})[1])
                    if state['job']['phase'] in ('failed', 'completed'):
                        break
                    time.sleep(.05)
                self.assertEqual(state['job']['phase'], 'completed', state['job'])
                self.assertEqual(state['result']['metrics']['a1']['value'], 0)
                report = json.loads(next((root / 'output').glob('*.json')).read_text(encoding='utf-8'))
                self.assertIsNotNone(report['source']['paired_sha256'])
                self.assertEqual(report['period_end'], '2026-01-01T00:00:00+03:00')
                import sqlite3
                from contextlib import closing
                with closing(sqlite3.connect(root / 'data_local' / 'core.sqlite3')) as db:
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM sources').fetchone()[0], 2)

    def test_pair_conflict_is_not_silently_analyzed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            row = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00',
                   'from': 'Alice', 'from_id': 'user1', 'text': 'hello', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'}
            raw, enriched = root / 'raw.json', root / 'enriched.json'
            raw.write_text(json.dumps({'id': 5, 'messages': [row]}), encoding='utf-8')
            enriched.write_text(json.dumps({'id': 5, 'messages': [{**row, 'text': 'changed',
                'local_asr': {'status': 'completed', 'text': 'speech'}}]}), encoding='utf-8')
            host = f'127.0.0.1:{self.port}'
            headers = {'Host': host, 'Content-Type': 'application/json',
                       'Origin': f'http://{host}', 'X-Session-Token': self.app.token}
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(enriched)):
                    self.request('POST', '/api/select', headers, b'{}')
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(raw)):
                    self.request('POST', '/api/select-pair', headers, b'{}')
                payload = json.dumps({'chat_id': '5', 'owner_id': 'user1', 'mode': 'combined'}).encode()
                self.assertTrue(json.loads(self.request('POST', '/api/start', headers, payload)[1])['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    state = json.loads(self.request('GET', '/api/state', {'Host': host})[1])
                    if state['job']['phase'] in ('failed', 'completed'):
                        break
                    time.sleep(.05)
                self.assertEqual(state['job']['phase'], 'failed')
                self.assertIsNone(state['result'])
                self.assertFalse((root / 'output').exists())

    def test_html_has_local_interface_and_session_token(self):
        status, body = self.request('GET', '/', {'Host': f'127.0.0.1:{self.port}'})
        self.assertEqual(status, 200)
        self.assertIn(self.app.token.encode(), body)
        self.assertIn('Источники'.encode(), body)

    def test_javascript_targets_existing_html_elements(self):
        ui = Path(__file__).resolve().parents[1] / 'src' / 'telegram_wrapped' / 'ui'
        html = (ui / 'index.html').read_text(encoding='utf-8-sig')
        script = (ui / 'app.js').read_text(encoding='utf-8-sig')
        targets = set(re.findall(r"\$\('([^']+)'\)", script))
        ids = set(re.findall(r'\bid="([^"]+)"', html))
        self.assertFalse(targets - ids, f'Missing DOM elements: {targets - ids}')
        self.assertNotIn('???', script)
        self.assertNotIn('???', html)
        css = (ui / 'style.css').read_text(encoding='utf-8-sig')
        self.assertRegex(css, r'\[hidden\]\s*\{\s*display\s*:\s*none\s*!important')

    def test_cancel_during_import_does_not_publish_results(self):
        from telegram_wrapped.core.sources import load_messages as actual_load
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / 'source.json'
            fixture.write_text(json.dumps({'id': 5, 'messages': [
                {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00',
                 'from_id': 'user1', 'text': 'synthetic'}]}), encoding='utf-8')
            entered, release = threading.Event(), threading.Event()
            def delayed(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise RuntimeError('test timeout')
                return actual_load(*args, **kwargs)
            with patch('telegram_wrapped.local_ui._PROJECT', root), \
                 patch('telegram_wrapped.local_ui._pick_file', return_value=str(fixture)), \
                 patch('telegram_wrapped.local_ui.load_messages', side_effect=delayed):
                self.assertIn('source', self.app.select())
                self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'user1'})['started'])
                self.assertTrue(entered.wait(5))
                try:
                    self.assertTrue(self.app.cancel()['cancelling'])
                    self.assertEqual(self.app.state()['job']['phase'], 'cancelling')
                finally:
                    release.set()
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and self.app.state()['job']['phase'] == 'cancelling':
                    time.sleep(.02)
                self.assertEqual(self.app.state()['job']['phase'], 'cancelled')
                self.assertIsNone(self.app.state()['result'])
                self.assertFalse((root / 'output').exists())
                self.assertFalse((root / 'data_local' / 'runs').exists())

    def test_cancel_calculation_stops_process_without_publishing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / 'source.json'
            fixture.write_text(json.dumps({'id': 5, 'messages': [
                {'id': i, 'type': 'message', 'date': '2026-01-02T12:00:00',
                 'from_id': 'user1', 'text': 'synthetic'} for i in range(1, 2001)]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), \
                 patch('telegram_wrapped.local_ui._pick_file', return_value=str(fixture)):
                self.app.select()
                self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if self.app.state()['job']['phase'] == 'calculating' and self.app.process is not None:
                        break
                    time.sleep(.01)
                self.assertEqual(self.app.state()['job']['phase'], 'calculating')
                process = self.app.process
                self.assertTrue(self.app.cancel()['cancelling'])
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and self.app.state()['job']['phase'] == 'cancelling':
                    time.sleep(.02)
                self.assertEqual(self.app.state()['job']['phase'], 'cancelled')
                self.assertFalse(process.is_alive())
                self.assertIsNone(self.app.state()['result'])
                self.assertFalse((root / 'output').exists())
                self.assertFalse((root / 'data_local' / 'runs').exists())

    def test_cancel_during_saving_is_rejected(self):
        self.app.job = {'phase': 'saving'}
        self.assertIn('error', self.app.cancel())
        self.assertEqual(self.app.job['phase'], 'saving')

    def test_cancellation_requires_session_token(self):
        base = {'Host': f'127.0.0.1:{self.port}', 'Content-Type': 'application/json',
                'Origin': f'http://127.0.0.1:{self.port}'}
        self.assertEqual(self.request('POST', '/api/cancel', base, b'{}')[0], 403)

    def test_charts_render_synthetic_values_and_empty_state(self):
        import shutil
        import subprocess
        if not shutil.which('node'):
            self.skipTest('Node.js is not installed')
        ui = Path(__file__).resolve().parents[1] / 'src' / 'telegram_wrapped' / 'ui' / 'app.js'
        harness = r"""
const fs = require('fs'), vm = require('vm');
class Element {constructor(tag){this.tag=tag;this.children=[];this.style={};this.dataset={};this.hidden=true;this.textContent='';this.value='';} append(...x){this.children.push(...x)} replaceChildren(...x){this.children=x} setAttribute(){} addEventListener(){} querySelectorAll(){return [];} }
const els={}; global.window=global; global.requestAnimationFrame=callback=>callback(); global.localStorage={getItem:()=>null,setItem:()=>{}}; global.document={createElement:tag=>new Element(tag),getElementById:id=>els[id] ||= new Element(id),querySelector:()=>({content:'token'})};
vm.runInThisContext(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'metric-presentation.js'),'utf8'));
let code=fs.readFileSync(process.argv[1],'utf8').replace('refresh();\nhistory();','');
vm.runInThisContext(code);
showCharts({metrics:{
  b12:{status:'computed',value:{calendar:{'2026-01-01':2,'2026-01-02':1}}},
  b13:{status:'computed',value:{by_month:{'2026-01':3}}},
  a1:{status:'computed',value:3,details:{by_actor:{'u1':2,'u2':1}}},
}});
const flatten=e=>[e.textContent,...e.children.flatMap(flatten)];
const rendered=flatten(els['charts-content']);
if(!rendered.includes('Календарь активности по дням')||!rendered.includes('01.26')||!rendered.includes('u1')||!rendered.includes('66,67 %'))process.exit(2);
showCharts({metrics:{}}); if(els['charts-content'].children.length!==1 || !flatten(els['charts-content']).includes('Данные об активности недоступны.'))process.exit(3);
document.getElementById('draft').hidden=false;renderDraft([{metric_id:'a1',note:'chat 5'}]);
resetForNewRun();if(!els.draft.hidden || els['draft-list'].children.length)process.exit(4);
renderDraft([{metric_id:'b1',note:'chat 6'}]);if(flatten(els['draft-list']).includes('a1'))process.exit(5);
showMetrics({catalog:{a1:{name:'current name',definition:'current formula',category:'cat',level:1}},metrics:{a1:{name:'saved name',definition:'saved formula',value:2,status:'partial'}}});
let labels=flatten(els['metric-list']);if(!labels.includes('saved name')||!labels.includes('saved formula')||labels.includes('current formula'))process.exit(6);
showMetrics({catalog:{a1:{name:'current name',definition:'current formula',category:'cat',level:1}},metrics:{a1:{value:2,status:'partial'}}});
labels=flatten(els['metric-list']);if(labels.includes('saved formula')||!labels.some(x=>x && x.length>10))process.exit(7);
showAsrQuality({status:'partial',total:{eligible:3,completed:1,failed:1,missing:1,known_duration_seconds:12,unknown_duration_count:2},by_type:{voice_message:{eligible:1}},by_sender:{'u1':{eligible:2}},unknown_sender:{eligible:0}});
labels=flatten(els['asr-quality-content']);if(!labels.includes('u1')||!labels.includes('12')||!labels.includes('1'))process.exit(8);
document.getElementById('slice-author').value='u1';document.getElementById('slice-month').value='';
const metric={value:null,status:'unavailable',units:'unknown',warnings:['словарь отсутствует']};
const metrics=Object.fromEntries(['a1','a2','a3','a4','c1','c2','c3','c5','c6','c10','c16','g1'].map(id=>[id,metric]));
metrics.f2={value:[{word:'<script>synthetic</script>',count:2},{word:'second',count:1}],status:'partial',units:'words',warnings:[]};
global.fetch=async()=>({json:async()=>({phase:'completed',metrics})});
lastResult={catalog:{},metrics:Object.fromEntries(Object.keys(metrics).map(id=>[id,{value:1,status:'computed'}]))};
pollSlice(sliceGeneration).then(()=>{const root=els['metric-list'],labels=flatten(root);if(!labels.includes('<script>synthetic</script>')||!labels.includes('second')||!labels.includes('g1')||!labels.some(x=>x.includes('Недоступно')))process.exit(9);const containsScript=e=>e.tag==='script'||e.children.some(containsScript);if(containsScript(root))process.exit(10);}).catch(()=>process.exit(11));
"""
        completed = subprocess.run(['node', '-e', harness, str(ui)], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_invalid_timezone_is_rejected_before_start(self):
        self.app.source = {'chats': [{'id': '5', 'participants': [{'id': 'user1'}]}]}
        self.app.path = 'unused'
        result = self.app.start({'chat_id': '5', 'owner_id': 'user1', 'timezone': 'Invalid/Zone'})
        self.assertIn('error', result)
        self.assertEqual(self.app.job['phase'], 'idle')

    def test_coverage_validation_and_run_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic'}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                base = {'chat_id': '5', 'owner_id': 'user1', 'period_start': '2026-01-01T00:00:00+03:00',
                        'period_end': '2026-02-01T00:00:00+03:00'}
                self.assertIn('error', self.app.start({**base, 'coverage_complete': True}))
                self.assertIn('error', self.app.start({**base, 'coverage_start': '2026-01-01T00:00:00'}))
                def calculate(extra):
                    self.assertTrue(self.app.start({**base, **extra})['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                        time.sleep(.05)
                    self.assertEqual(self.app.state()['job']['phase'], 'completed')
                    return self.app.current_run
                unknown = calculate({})
                self.assertEqual(unknown['analysis_config']['chat_coverage'], [])
                window = {'coverage_start': base['period_start'], 'coverage_end': base['period_end']}
                partial = calculate(window)
                self.assertFalse(partial['analysis_config']['chat_coverage'][0]['complete'])
                self.assertEqual(partial['metrics']['a1']['status'], 'partial')
                full = calculate({**window, 'coverage_complete': True})
                self.assertTrue(full['analysis_config']['chat_coverage'][0]['complete'])
                self.assertTrue(full['coverage_declaration']['complete'])
                self.assertEqual(sum(full['status_counts'].values()), 134)
                self.assertEqual(full['metrics']['a1']['status'], 'computed')
                self.assertFalse(self.app.state()['job']['cache_hit'])
                self.assertTrue(self.app.start_slice({'author_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating':
                    time.sleep(.05)
                self.assertEqual(self.app.slice_state()['metrics']['a1']['status'], 'computed')

    def test_pair_coverage_declarations_survive_reimports_and_cache_hits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw, enriched = root / 'raw.json', root / 'enriched.json'
            row = {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00',
                   'from_id': 'user1', 'text': '', 'media_type': 'voice_message', 'file': 'voice/test.ogg'}
            raw.write_text(json.dumps({'id': 5, 'messages': [row]}), encoding='utf-8')
            enriched.write_text(json.dumps({'id': 5, 'messages': [{**row,
                'local_asr': {'status': 'completed', 'text': 'synthetic'}}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(raw)):
                    self.assertIn('source', self.app.select())
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(enriched)):
                    self.assertIn('source', self.app.select_pair())
                base = {'chat_id': '5', 'owner_id': 'user1',
                        'period_start': '2026-01-01T00:00:00+03:00',
                        'period_end': '2026-02-01T00:00:00+03:00'}
                window = {'coverage_start': base['period_start'], 'coverage_end': base['period_end']}
                for extra, expected_hit in (({}, False), (window, False),
                        ({**window, 'coverage_complete': True}, False),
                        ({**window, 'coverage_complete': True}, True), ({}, True)):
                    self.assertTrue(self.app.start({**base, **extra})['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                        time.sleep(.05)
                    state = self.app.state()['job']
                    self.assertEqual(state['phase'], 'completed', state)
                    self.assertEqual(state['cache_hit'], expected_hit)
                with closing(sqlite3.connect(root / 'data_local' / 'core.sqlite3')) as db:
                    sources = db.execute('SELECT id FROM sources ORDER BY id').fetchall()
                    self.assertEqual(len(sources), 2)
                    for (source_id,) in sources:
                        rows = db.execute('SELECT start, end, source, complete FROM coverage_declarations WHERE source_id=? ORDER BY complete', (source_id,)).fetchall()
                        self.assertEqual(rows, [(base['period_start'], base['period_end'], 'owner_declared', 0),
                                                (base['period_start'], base['period_end'], 'owner_declared', 1)])
                        self.assertEqual(db.execute('SELECT complete FROM coverage WHERE source_id=?', (source_id,)).fetchone()[0], 0)

    def test_coverage_half_open_across_dst_and_offset_validation(self):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo('America/New_York')
        except ZoneInfoNotFoundError:
            self.skipTest('IANA timezone data unavailable')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [
                {'id': 1, 'type': 'message', 'date': '2026-03-08T01:00:00-05:00', 'from_id': 'user1', 'text': 'start'},
                {'id': 2, 'type': 'message', 'date': '2026-03-08T03:00:00-04:00', 'from_id': 'user1', 'text': 'middle'},
                {'id': 3, 'type': 'message', 'date': '2026-03-08T04:00:00-04:00', 'from_id': 'user1', 'text': 'end'}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                params = {'chat_id': '5', 'owner_id': 'user1', 'timezone': 'America/New_York',
                    'period_start': '2026-03-08T01:00:00-05:00', 'period_end': '2026-03-08T04:00:00-04:00',
                    'coverage_start': '2026-03-08T01:00:00-05:00', 'coverage_end': '2026-03-08T04:00:00-04:00',
                    'coverage_complete': True}
                self.assertIn('error', self.app.start({**params, 'coverage_end': '2026-03-08T04:00:00-05:00'}))
                self.assertIn('error', self.app.start({**params, 'period_start': '2026-03-08T02:30:00-05:00'}))
                self.assertTrue(self.app.start(params)['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                    time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'completed')
                self.assertEqual(self.app.state()['result']['metrics']['a1']['value'], 2)

    def test_author_share_slice_uses_all_three_authors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [
                {'id': n, 'type': 'message', 'date': '2026-01-02T12:00:00',
                 'from_id': f'user{n}', 'text': 'synthetic'} for n in (1, 2, 3)]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                    time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'completed')
                def sliced(params):
                    self.assertTrue(self.app.start_slice(params)['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating':
                        time.sleep(.05)
                    self.assertEqual(self.app.slice_state()['phase'], 'completed')
                    return self.app.slice_state()['metrics']['a2']
                share = sliced({'author_id': 'user1'})
                self.assertEqual(share['numerator'], 1)
                self.assertEqual(share['denominator'], 3)
                self.assertAlmostEqual(share['value'], 100 / 3)
                self.assertEqual(sliced({'author_id': 'user1', 'month': '2026-01'})['status'], 'not_applicable')

    def test_author_duration_slice_marks_unknown_and_excludes_circles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            rows = [
                {'id': 1, 'type': 'message', 'media_type': 'voice_message', 'duration_seconds': 30, 'from_id': 'u1'},
                {'id': 2, 'type': 'message', 'media_type': 'voice_message', 'from_id': 'u1'},
                {'id': 3, 'type': 'message', 'media_type': 'video_message', 'duration_seconds': 50, 'from_id': 'u1'},
                {'id': 4, 'type': 'message', 'media_type': 'voice_message', 'duration_seconds': 90, 'from_id': 'u2'},
            ]
            for row in rows: row['date'] = '2026-01-02T12:00:00'
            source.write_text(json.dumps({'id': 5, 'messages': rows}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'u1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'): time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'completed')
                self.assertTrue(self.app.start_slice({'author_id': 'u1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.slice_state()['phase'] == 'calculating': time.sleep(.05)
                result = self.app.slice_state()['metrics']
                self.assertEqual(result['c2']['value'], 30)
                self.assertAlmostEqual(result['c1']['value'], 30 / 3600)
                self.assertEqual(result['c1']['status'], 'partial')
                self.assertTrue(result['c1']['warnings'])
                self.assertEqual(result['c3']['value']['voice_message'], 2)
                self.assertEqual(result['c3']['value']['audio'], 0)
                self.assertEqual(result['c5']['value'], 30)
                self.assertEqual(result['c5']['numerator'], 30)
                self.assertEqual(result['c5']['denominator'], 1)
                self.assertTrue(result['c5']['warnings'])
                self.assertEqual(result['c10']['value'], 1)
                self.assertEqual(result['c10']['units'], 'video_messages')
                self.assertAlmostEqual(result['c16']['value'], 2 / 3)
                self.assertEqual(result['c16']['numerator'], 2)
                self.assertEqual(result['c16']['denominator'], 3)
                self.assertEqual(result['c6']['status'], 'unavailable')

    def test_missing_single_chat_id_requires_explicit_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic'}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.assertIn('error', self.app.select({}))
                self.assertIn('error', self.app.select({'chat_id_override': '../bad'}))
                selected = self.app.select({'chat_id_override': 'local-chat-1'})
                self.assertEqual(selected['source']['chats'][0]['id'], 'local-chat-1')
                self.assertTrue(self.app.start({'chat_id': 'local-chat-1', 'owner_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                    time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'completed')
                manifest = self.app.current_run['source_manifest']
                self.assertIsNone(manifest['sources'][0]['chat_id'])
                self.assertEqual(manifest['sources'][0]['mapped_chat_id'], 'local-chat-1')

    def test_enriched_source_manifest_is_portable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': '',
                'media_type': 'voice_message', 'file': 'voice/a.ogg',
                'local_asr': {'status': 'completed', 'text': 'synthetic'}}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.assertIn('source', self.app.select())
                self.assertTrue(self.app.start({'chat_id': '5', 'owner_id': 'user1'})['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'): time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'completed')
                manifest = self.app.current_run['source_manifest']
                self.assertEqual(manifest['sources'][0]['role'], 'enriched')
                self.assertEqual({d['kind'] for d in manifest['decisions']}, {'selected', 'asr_preference'})
                portable = json.loads(next((root / 'output').glob('*.json')).read_text(encoding='utf-8'))
                self.assertEqual(portable['source_manifest'], json.loads(json.dumps(manifest)))
                self.assertNotIn(str(root), json.dumps(portable['source_manifest']))

    def test_override_rejected_for_full_account(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.json'
            source.write_text(json.dumps({'chats': {'list': [{'messages': []}, {'messages': []}]}}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.assertIn('error', self.app.select({'chat_id_override': 'same'}))

    def test_cache_hit_and_forced_recalculation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.json'
            source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'synthetic', 'media_type': 'voice_message', 'file': 'voice/synthetic.ogg'},
                {'id': 2, 'type': 'message', 'date': '2026-01-02T13:00:00',
                 'from_id': 'user2', 'text': 'synthetic reply'}]}), encoding='utf-8')
            with patch('telegram_wrapped.local_ui._PROJECT', root), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
                self.app.select()
                params = {'chat_id': '5', 'owner_id': 'user1'}
                def run(data):
                    self.assertTrue(self.app.start(data)['started'])
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                        time.sleep(.05)
                    self.assertEqual(self.app.state()['job']['phase'], 'completed')
                    return self.app.state()['job']
                self.assertFalse(run(params)['cache_hit'])
                self.assertTrue(run(params)['cache_hit'])
                self.assertEqual(self.app.current_run['source_manifest']['sources'][0]['role'], 'unknown')
                self.assertFalse(any(d['kind'] == 'asr_preference' for d in self.app.current_run['source_manifest']['decisions']))
                before = self.app.state()['result']['metrics']
                history = self.app.history()
                self.assertTrue(self.app.open_run({'run_id': history[0]['id']})['opened'])
                self.assertEqual(self.app.state()['result']['metrics'], before)
                cache_file = next((root / 'data_local' / 'cache').glob('*.json'))
                cache_file.write_text('{broken', encoding='utf-8')
                self.assertFalse(run(params)['cache_hit'])
                self.assertFalse(run({**params, 'force': True})['cache_hit'])
                self.assertFalse(run({**params, 'mode': 'written'})['cache_hit'])
                self.assertFalse(run({**params, 'owner_id': 'user2'})['cache_hit'])
                self.assertFalse(run({**params, 'period_start': '2025-12-02T00:00:00+03:00'})['cache_hit'])
                self.assertFalse(run({**params, 'timezone': 'UTC',
                    'period_start': '2025-12-01T00:00:00+00:00',
                    'period_end': '2027-01-01T00:00:00+00:00'})['cache_hit'])
                enriched = root / 'enriched.json'
                copy = json.loads(source.read_text(encoding='utf-8'))
                copy['messages'][0]['local_asr'] = {'status': 'completed', 'text': 'synthetic speech'}
                enriched.write_text(json.dumps(copy), encoding='utf-8')
                with patch('telegram_wrapped.local_ui._pick_file', return_value=str(enriched)):
                    self.assertIn('source', self.app.select_pair())
                self.assertFalse(run(params)['cache_hit'])
                self.assertTrue(run(params)['cache_hit'])
                self.assertTrue(self.app.clear_pair()['cleared'])
                source.write_text(json.dumps({'id': 5, 'messages': [{'id': 1, 'type': 'message',
                    'date': '2026-01-02T12:00:00', 'from_id': 'user1', 'text': 'changed'}]}), encoding='utf-8')
                self.assertTrue(self.app.start(params)['started'])
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline and self.app.state()['job']['phase'] not in ('completed', 'failed'):
                    time.sleep(.05)
                self.assertEqual(self.app.state()['job']['phase'], 'failed')
                self.assertIsNone(self.app.state()['result'])

    def test_evidence_retains_undated_messages_after_dated_messages(self):
        from telegram_wrapped.core.sources import inspect_source
        from telegram_wrapped.core.storage import import_source
        from telegram_wrapped.analytics.models import AnalysisConfig
        from telegram_wrapped.local_ui import _encode_config
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input.json'
            rows = [{'id': 1, 'type': 'message', 'date': '2026-01-01T10:00:00', 'from_id': 'u', 'text': 'dated'},
                    {'id': 2, 'type': 'message', 'from_id': 'u', 'text': 'undated'},
                    {'id': 3, 'type': 'message', 'from_id': 'u', 'text': 'undated next'}]
            source.write_text(json.dumps({'id': 5, 'messages': rows}), encoding='utf-8')
            (root / 'data_local').mkdir()
            import_source(source, root / 'data_local' / 'core.sqlite3', '5', timezone='Europe/Moscow')
            digest = inspect_source(source)['sha256']
            self.app.current_run = {'chat_id': '5', 'source': {'sha256': digest},
                'analysis_config': _encode_config(AnalysisConfig(timezone='UTC')),
                'metrics': {'b2': {'evidence': [{'chat_id': '5', 'message_id': 2}]}}}
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                result = self.app.evidence({'metric_id': 'b2'})
                self.assertIsNone(result['message']['timestamp'])
                self.assertEqual(result['previous']['timestamp'], '2026-01-01T10:00:00+00:00')
                self.assertEqual(result['following']['message_id'], '3')

    def test_evidence_uses_analytics_id_order_and_exposes_unix_timestamp(self):
        from telegram_wrapped.core.sources import inspect_source
        from telegram_wrapped.core.storage import import_source
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input.json'
            rows = [{'id': i, 'type': 'message', 'date_unixtime': '1767261600',
                     'from_id': 'u', 'text': str(i)} for i in (9, 10, 11)]
            source.write_text(json.dumps({'id': 5, 'messages': rows}), encoding='utf-8')
            (root / 'data_local').mkdir()
            import_source(source, root / 'data_local' / 'core.sqlite3', '5')
            digest = inspect_source(source)['sha256']
            self.app.current_run = {'chat_id': '5', 'source': {'sha256': digest}, 'metrics': {
                'b2': {'evidence': [{'account_id': None, 'chat_id': '5', 'message_id': 11}]}}}
            from telegram_wrapped.analytics.models import AnalysisConfig
            from telegram_wrapped.local_ui import _encode_config
            self.app.current_run['analysis_config'] = _encode_config(AnalysisConfig())
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                result = self.app.evidence({'metric_id': 'b2', 'offset': 0})
                self.assertEqual(result['previous']['message_id'], '10')
                self.assertEqual(result['following']['message_id'], '9')
                self.assertIsNotNone(result['message']['timestamp'])

    def test_evidence_context_is_scoped_to_run_and_paginated(self):
        from telegram_wrapped.core.sources import inspect_source
        from telegram_wrapped.core.storage import import_source
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'input.json'
            rows = [
                {'id': 1, 'type': 'message', 'date': '2026-01-01T10:00:00', 'from_id': 'u', 'text': 'before'},
                {'id': 2, 'type': 'message', 'date': '2026-01-01T11:00:00', 'from_id': 'u',
                 'text': '<script>synthetic</script>', 'reply_to_message_id': 1,
                 'local_asr': {'status': 'completed', 'text': 'spoken'},
                 'reactions': [{'emoji': 'x', 'count': 2}]},
                {'id': 3, 'type': 'message', 'date': '2026-01-01T12:00:00', 'from_id': 'u', 'text': 'after'},
            ]
            source.write_text(json.dumps({'id': 5, 'messages': rows}), encoding='utf-8')
            (root / 'data_local').mkdir()
            import_source(source, root / 'data_local' / 'core.sqlite3', '5')
            digest = inspect_source(source)['sha256']
            app = LocalApplication()
            app.current_run = {'chat_id': '5', 'source': {'sha256': digest}, 'metrics': {
                'b2': {'evidence': [{'account_id': None, 'chat_id': '5', 'message_id': 2},
                                    {'account_id': None, 'chat_id': 'different', 'message_id': 1}]}}}
            with patch('telegram_wrapped.local_ui._PROJECT', root):
                result = app.evidence({'metric_id': 'b2', 'offset': 0})
                self.assertIn('недоступны', result['error'].lower())
                from telegram_wrapped.analytics.models import AnalysisConfig
                from telegram_wrapped.local_ui import _encode_config
                app.current_run['analysis_config'] = _encode_config(AnalysisConfig(timezone='UTC'))
                result = app.evidence({'metric_id': 'b2', 'offset': 0})
                self.assertEqual(result['message']['timestamp'], '2026-01-01T11:00:00+00:00')
                self.assertEqual(result['previous']['text'], 'before')
                self.assertEqual(result['message']['text'], '<script>synthetic</script>')
                self.assertEqual(result['message']['spoken_text'], 'spoken')
                self.assertEqual(result['message']['reactions'][0]['count'], 2)
                self.assertEqual(result['following']['text'], 'after')
                self.assertIn('error', app.evidence({'metric_id': 'b2', 'offset': 1}))
            with tempfile.TemporaryDirectory() as missing, patch('telegram_wrapped.local_ui._PROJECT', Path(missing)):
                self.assertIn('error', app.evidence({'metric_id': 'b2', 'offset': 0}))


if __name__ == '__main__':
    unittest.main()

def test_preset_boundaries_use_run_timezone_and_include_last_instant(tmp_path):
    from telegram_wrapped.local_ui import LocalApplication
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'date': '2026-01-01T12:00:00', 'text': 'x'}, {'id': 2, 'from_id': 'u', 'date': '2026-01-01T12:00:01.123456', 'text': 'x'}]}), encoding='utf-8')
    app = LocalApplication()
    with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)), patch.object(app, '_calculate'):
        app.select()
        assert app.start({'chat_id': '1', 'owner_id': 'u', 'timezone': 'UTC', 'start_mode': 'first', 'end_mode': 'last'})['started']
        config = app._calculate.call_args.args[5]
        assert config.period_start.isoformat() == '2026-01-01T12:00:00+00:00'
        assert config.period_end.isoformat() == '2026-01-01T12:00:01.123457+00:00'

def test_explicit_multi_selection_preserves_both_sources(tmp_path):
    paths = []
    for name in ('raw', 'enriched'):
        path = tmp_path / (name + '.json')
        path.write_text(json.dumps({'id': 1, 'messages': []}), encoding='utf-8')
        paths.append(str(path))
    app = LocalApplication()
    with patch('telegram_wrapped.local_ui._pick_file', return_value=tuple(paths)):
        result = app.select()
    assert len(result['sources']) == 2
    assert app.path == paths[0] and app.pair_path == paths[1]
    assert all('path' not in item for item in result['sources'])

def test_media_descriptor_rejects_unsafe_and_unsupported_paths(tmp_path):
    app = LocalApplication()
    app.media_root = tmp_path
    app.current_run = {'source': {'sha256': 'a' * 64}}
    (tmp_path / 'voice.ogg').write_bytes(b'OggSsynthetic')
    assert app._media_descriptor({'file': 'voice.ogg', 'media_type': 'voice_message'})['url'].startswith('/api/media/')
    assert app._media_descriptor({'file': '../secret.ogg'})['url'] is None
    assert app._media_descriptor({'file': 'page.html'})['url'] is None

def test_media_gallery_follows_run_evidence_and_uses_local_thumbnails(tmp_path):
    from telegram_wrapped.core.storage import import_source

    data = tmp_path / 'data_local'
    data.mkdir()
    media = tmp_path / 'media'
    media.mkdir()
    (media / 'preview.jpg').write_bytes(b'synthetic placeholder')
    (media / 'sticker.webp').write_bytes(b'synthetic placeholder')
    emoji_paths = ['media/sticker.webp']
    for number in range(12):
        relative = f'media/emoji-{number}.webp'
        (tmp_path / relative).write_bytes(b'synthetic placeholder')
        emoji_paths.append(relative)
    emoji_parts = [
        {'type': 'custom_emoji', 'text': f'🙂{position}', 'document_id': relative}
        for position, relative in enumerate(emoji_paths)
    ]
    source = tmp_path / 'result.json'
    source.write_text(json.dumps({'id': 5, 'messages': [
        {'id': 1, 'type': 'message', 'from_id': 'alice', 'text': '', 'media_type': 'animated',
         'file': 'media/not-downloaded.mp4', 'thumbnail': 'media/preview.jpg'},
        {'id': 2, 'type': 'message', 'text': '', 'media_type': 'animation',
         'file': '../outside.mp4', 'thumbnail': '../outside.jpg'},
        {'id': 3, 'type': 'message', 'text': '🙂', 'text_entities': emoji_parts[:12]},
        {'id': 4, 'type': 'message', 'text': '🙂', 'text_entities': [emoji_parts[0], emoji_parts[12]]},
        {'id': 5, 'type': 'message', 'media_type': 'sticker', 'file': 'media/sticker.webp'},
        {'id': 6, 'type': 'message', 'media_type': 'sticker', 'file': 'media/sticker.webp'},
    ]}), encoding='utf-8')
    app = LocalApplication()
    with patch('telegram_wrapped.local_ui._PROJECT', tmp_path), patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
        digest = app.select()['source']['sha256']
        import_source(source, data / 'core.sqlite3', '5')
        app.current_run = {'chat_id': '5', 'source': {'sha256': digest}, 'metrics': {
            'e13': {
                'value': {'by_actor': {'alice': {'top': [{'key': 'gif-id', 'count': 2}]}}},
                'details': {'preview_keys_by_actor': {'alice': [{'chat_id': '5', 'message_id': 1}]}},
                'evidence': [
                    {'chat_id': 'other', 'message_id': 1},
                    {'chat_id': '5', 'message_id': 1},
                    {'chat_id': '5', 'message_id': 2},
                ],
            },
            'e6': {'evidence': [{'chat_id': '5', 'message_id': 3}, {'chat_id': '5', 'message_id': 4}]},
            'e10': {
                'value': {'top': [{'count': 3}, {'count': 1}]},
                'details': {'preview_keys': [{'chat_id': '5', 'message_id': 5}, {'chat_id': 'other', 'message_id': 6}]},
                'evidence': [{'chat_id': 'other', 'message_id': 6}, {'chat_id': '5', 'message_id': 5}],
            },
        }}
        gifs = app.media_gallery({'metric_id': 'e13'})
        assert len(gifs['items']) == 1
        gif = gifs['items'][0]
        assert gif['evidence_offset'] == 1
        assert gif['media']['preview_only']
        assert gif['media']['kind'] == 'animation'
        assert gif['media']['mime'] == 'image/jpeg'
        assert gifs['missing'] == 1 and gifs['next_offset'] is None
        assert app.media_gallery({'metric_id': 'e13', 'actor_id': 'bob'})['items'] == []
        selected_gif, = app.media_gallery({'metric_id': 'e13', 'actor_id': 'alice', 'ranked': True})['items']
        assert selected_gif['media']['preview_only']
        assert (selected_gif['rank'], selected_gif['count'], selected_gif['evidence_offset']) == (1, 2, 1)
        emoji = app.media_gallery({'metric_id': 'e8'})
        assert [item['label'] for item in emoji['items']] == [f'🙂{i}' for i in range(10)]
        assert all(item['media']['mime'] == 'image/webp' for item in emoji['items'])
        more = app.media_gallery({'metric_id': 'e8', 'offset': emoji['next_offset']})
        assert [item['label'] for item in more['items']] == ['🙂10', '🙂11', '🙂12']
        assert [item['evidence_offset'] for item in more['items']] == [0, 0, 1]
        assert more['next_offset'] is None
        assert app.media_gallery({'metric_id': 'e13', 'offset': 2})['items'] == []
        assert app.media_gallery({'metric_id': 'i4'}).get('error')
        ranked = app.media_gallery({'metric_id': 'e10', 'ranked': True})
        assert [(item['rank'], item['count'], item['evidence_offset']) for item in ranked['items']] == [
            (1, 3, 1), (2, 1, None),
        ]
        assert ranked['items'][0]['media']['mime'] == 'image/webp'
        assert ranked['items'][1]['media']['url'] is None

def test_media_range_http_and_stale_token(tmp_path):
    app = LocalApplication()
    app.media_root = tmp_path
    app.current_run = {'source': {'sha256': 'a' * 64}}
    (tmp_path / 'voice.ogg').write_bytes(b'0123456789')
    url = app._media_descriptor({'file': 'voice.ogg'})['url']
    server = create_server(app, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1])
        conn.request('GET', url, headers={'Range': 'bytes=2-5'})
        response = conn.getresponse()
        assert response.status == 206 and response.read() == b'2345'
        assert response.getheader('Content-Range') == 'bytes 2-5/10'
        conn.close()
        app.current_run = {}
        conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1])
        conn.request('GET', url)
        assert conn.getresponse().status == 404
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

def test_preset_without_dated_messages_is_rejected(tmp_path):
    source = tmp_path / 'source.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'text': 'x'}]}), encoding='utf-8')
    app = LocalApplication()
    with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)):
        app.select()
        assert 'error' in app.start({'chat_id': '1', 'owner_id': 'u', 'start_mode': 'first'})
        assert app.state()['job']['phase'] == 'idle'

def test_dst_repeated_hour_presets_and_filter(tmp_path):
    from telegram_wrapped.analytics.context import AnalysisContext
    from telegram_wrapped.core.sources import load_messages
    source = tmp_path / 's.json'
    source.write_text(json.dumps({'id': 1, 'messages': [{'id': 1, 'from_id': 'u', 'date': '2026-11-01T01:50:00-04:00'}, {'id': 2, 'from_id': 'u', 'date': '2026-11-01T01:10:00-05:00'}]}), encoding='utf-8')
    app = LocalApplication()
    with patch('telegram_wrapped.local_ui._pick_file', return_value=str(source)), patch.object(app, '_calculate'):
        app.select()
        assert app.start({'chat_id':'1', 'owner_id':'u', 'timezone':'America/New_York', 'start_mode':'first', 'end_mode':'last'})['started']
        config = app._calculate.call_args.args[5]
        assert config.period_start.isoformat() == '2026-11-01T01:50:00-04:00'
        assert config.period_end.isoformat() == '2026-11-01T01:10:00.000001-05:00'
        assert len(AnalysisContext.from_messages(load_messages(source, '1', timezone='America/New_York'), config).messages) == 2

def test_legacy_history_recovers_only_matching_source_participants(tmp_path):
    from telegram_wrapped.analytics.registry import METRIC_DEFINITIONS
    root = tmp_path / 'data_local'; (root / 'runs').mkdir(parents=True)
    digest = 'a' * 64; run_id = 'b' * 32
    (root / 'runs' / ('run-' + run_id + '.json')).write_text(json.dumps({'metrics': {key: {} for key in METRIC_DEFINITIONS}, 'source': {'sha256': digest}, 'chat_id': 'synthetic'}), encoding='utf-8')
    with sqlite3.connect(root / 'core.sqlite3') as db:
        db.executescript('CREATE TABLE sources(id INTEGER, sha256 TEXT, account_id TEXT, chat_id TEXT); CREATE TABLE participants(source_id INTEGER, actor_id TEXT, display_name TEXT);')
        db.executemany('INSERT INTO sources VALUES (?,?,?,?)', [(1,digest,'','synthetic'), (2,'c'*64,'','synthetic')])
        db.executemany('INSERT INTO participants VALUES (?,?,?)', [(1,'u','Synthetic'), (2,'other','Other')])
    with patch('telegram_wrapped.local_ui._PROJECT', tmp_path):
        app = LocalApplication()
        assert app.open_run({'run_id': run_id})['opened']
        assert app.state()['result']['participants'] == [{'id':'u', 'name':'Synthetic'}]
