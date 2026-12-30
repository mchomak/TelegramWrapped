import unittest
from telegram_wrapped.core.semantic_ui import overlay
from telegram_wrapped.report_export import render_json
from unittest.mock import patch
from telegram_wrapped.local_ui import LocalApplication, create_server

class SemanticViewTests(unittest.TestCase):
    def test_synthetic_worker_errors_fail_wait_promptly_without_message(self):
        from test_semantic_ui_browser import wait_for_worker
        import threading
        failed = threading.Event()
        failed.set()
        with self.assertRaisesRegex(RuntimeError, 'claim: RuntimeError') as error:
            wait_for_worker(lambda: False, failed, ['claim: RuntimeError'], timeout=1)
        self.assertNotIn('private', str(error.exception))
    def test_benchmarks_match_exact_sha_and_report_sample_medians(self):
        from telegram_wrapped.core.semantic_ui import benchmark_profiles
        import tempfile, json
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'benchmark.json'
            file.write_text(json.dumps({'suite':'synthetic', 'results':[{'sha256':'abc','gpu_delta_mib':12,'rows':[{'prompt_per_second':10,'predicted_per_second':20},{'prompt_per_second':30,'predicted_per_second':40}]}]}), encoding='utf-8')
            result = benchmark_profiles({'one': {'sha256':'abc'}, 'other': {'sha256':'different'}}, file)
        self.assertEqual(result['one']['prefill'], 20)
        self.assertEqual(result['one']['decode'], 30)
        self.assertEqual(result['one']['gpu_delta_mib'], 12)
        self.assertNotIn('other', result)

    def test_shipped_synthetic_benchmark_matches_only_known_checkpoint(self):
        from telegram_wrapped.core.semantic_ui import benchmark_profiles
        from pathlib import Path
        path = Path(__file__).resolve().parents[1] / 'docs/semantic/benchmark-results-v1.json'
        result = benchmark_profiles({'known': {'sha256': '061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a'},
                                     'unknown': {'sha256': '0' * 64}}, path)
        self.assertGreater(result['known']['prefill'], 0)
        self.assertGreater(result['known']['decode'], 0)
        self.assertNotIn('unknown', result)
    def test_selective_revisions_preserve_other_stage_and_base(self):
        base = {'metrics': {'a1': {'value': 3}, 'i1': {'status': 'deferred'}, 'i4': {'status': 'deferred'}}}
        history = [
            {'id': 'new', 'snapshot': {'stages': ['events']}, 'metrics': {'i4': {'status': 'partial', 'value': 2}, 'i1': {'status': 'unavailable'}}},
            {'id': 'old', 'snapshot': {'stages': ['themes', 'events']}, 'metrics': {'i1': {'status': 'partial', 'value': 1}, 'i4': {'status': 'partial', 'value': 1}}},
        ]
        result = overlay(base, history)
        self.assertEqual(result['metrics']['i1']['value'], 1)
        self.assertEqual(result['metrics']['i4']['value'], 2)
        self.assertEqual(result['metrics']['a1']['value'], 3)
        self.assertEqual(base['metrics']['i1']['status'], 'deferred')
        self.assertEqual(result['semantic_revisions'], {'events': 'new', 'themes': 'old'})

    def test_unavailable_migration_does_not_break_panel(self):
        app = LocalApplication()
        app.repository = object()
        with patch('telegram_wrapped.core.semantic_jobs.readiness', side_effect=RuntimeError('private database detail')):
            state = app.semantic_state()
        self.assertFalse(state['readiness']['ready'])
        self.assertNotIn('private database detail', str(state))

    def test_disconnected_browser_during_response_is_silent(self):
        server = create_server(LocalApplication(), 0)
        try:
            handler = object.__new__(server.RequestHandlerClass)
            handler.send_response = lambda *args: None
            handler.send_header = lambda *args: None
            handler.end_headers = lambda: None
            for exception in (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                class Disconnected:
                    def write(self, data): raise exception()
                handler.wfile = Disconnected()
                handler._send(200, '{}')
                self.assertTrue(handler.close_connection)
            handler.end_headers = lambda: (_ for _ in ()).throw(ConnectionAbortedError())
            handler._send(200, '{}')
        finally:
            server.server_close()

    def test_comparison_j8_html_and_saved_evidence(self):
        from telegram_wrapped.core.comparison import comparison_html
        from telegram_wrapped.analytics.models import Message, MessageKey
        rid, cid = 'a' * 32, 'b' * 32
        ref = {'account_id': 'local', 'chat_id': '5', 'message_id': '1'}
        snapshot = {'id': cid, 'metrics': {'j8': {'status': 'partial', 'rows': [
            {'run_id': rid, 'candidates': [{'topic': 'travel', 'message_count': 1, 'evidence': [ref]}]}]}}}
        html = comparison_html(snapshot)
        self.assertIn('<table', html)
        self.assertIn('travel', html)
        class Repo:
            def get_comparison(self, ident): return snapshot
            def get_run(self, ident): return {'account_namespace': 'local', 'chat_id': '5', 'source_version_id': 7}
            def get_message(self, source, ident):
                self.assert_source = (source, ident)
                return Message(MessageKey('local', '5', '1'), written_text='synthetic topic evidence')
        app = LocalApplication()
        app.repository = Repo()
        result = app.comparison_evidence({'id': cid, 'run_id': rid, 'metric_id': 'j8', 'row': 0, 'candidate': 0})
        self.assertEqual(result['message']['text'], 'synthetic topic evidence')
        self.assertEqual(app.repository.assert_source, (7, '1'))

    def test_comparison_loads_saved_semantic_revisions(self):
        from test_comparison import entry
        from telegram_wrapped.core.semantic import VERSIONS
        a, b = entry('a' * 32, '1', 10), entry('b' * 32, '2', 10)
        entries = {x['run']['run_id']: x for x in (a, b)}
        class Repo:
            def get_run(self, ident): return entries[ident]['run']
            def get_features(self, ident): return entries[ident]['features']
            def save_comparison(self, snapshot): self.snapshot = snapshot
        def revisions(repo, ident):
            topic, chat = ('travel', '1') if ident == 'a' * 32 else ('work', '2')
            ref = {'account_id': 'acct', 'chat_id': chat, 'message_id': '1'}
            metric = {'status': 'partial', 'coverage': 1.0, 'method_version': VERSIONS['themes'],
                      'details': {'items': [{'topic': topic, 'evidence': [ref]}], 'taxonomy_version': 'semantic-topics-1',
                                  'model_key': 'model', 'topic_distribution': {topic: 1}}}
            return [{'id': ident, 'snapshot': {'stages': ['themes']}, 'metrics': {'i1': metric}}]
        app = LocalApplication()
        app.repository = Repo()
        with patch('telegram_wrapped.core.semantic_jobs.history', side_effect=revisions):
            result = app.compare({'run_ids': list(entries)})
        j8 = result['snapshot']['metrics']['j8']
        self.assertEqual(j8['status'], 'partial')
        self.assertEqual(j8['rows'][0]['candidates'][0]['topic'], 'travel')
        self.assertEqual(j8['rows'][0]['candidates'][0]['evidence'][0]['message_id'], '1')

    def test_polling_updates_open_result_without_invalidating_media_identity(self):
        app = LocalApplication()
        app.repository = object()
        app.current_run = {'run_id': 'a' * 32, 'metrics': {'i1': {'status': 'deferred'}}}
        app.semantic_base = {'run_id': 'a' * 32, 'metrics': dict(app.current_run['metrics'])}
        app.result = {'metrics': app.current_run['metrics']}
        opened = app.current_run
        app.media_tokens['synthetic'] = ('root', 'file', opened)
        revision = {'id': 'b' * 32, 'snapshot': {'stages': ['themes']}, 'metrics': {'i1': {'status': 'partial', 'value': 3}}}
        with patch('telegram_wrapped.core.semantic_jobs.readiness', return_value={'ready': True}), \
             patch('telegram_wrapped.core.semantic_jobs.history', return_value=[revision]):
            app.semantic_state()
        self.assertIsNot(app.current_run, opened)
        self.assertIs(app.media_tokens['synthetic'][2], app.current_run)
        self.assertEqual(app.current_run['metrics']['i1']['value'], 3)
        self.assertEqual(app.semantic_base['metrics']['i1']['status'], 'deferred')

    def test_late_history_does_not_replace_newly_opened_run(self):
        app = LocalApplication()
        app.repository = object()
        old = {'run_id': 'a' * 32, 'metrics': {'i1': {'status': 'deferred'}}}
        new = {'run_id': 'b' * 32, 'metrics': {'i1': {'status': 'deferred'}}}
        app.current_run = old
        app.semantic_base = old
        def switch(repo, run_id):
            app.current_run = new
            app.semantic_base = new
            return [{'id': 'c' * 32, 'snapshot': {'stages': ['themes'], 'config': {'owner_id': 'private'}}, 'metrics': {'i1': {'status': 'partial'}}}]
        with patch('telegram_wrapped.core.semantic_jobs.readiness', return_value={'ready': True}), \
             patch('telegram_wrapped.core.semantic_jobs.history', side_effect=switch):
            state = app.semantic_state()
        self.assertIs(app.current_run, new)
        self.assertEqual(state['history'], [])
        self.assertNotIn('private', str(state))

    def test_semantic_request_requires_open_run_and_checks_stage(self):
        app = LocalApplication()
        app.repository = object()
        self.assertIn('error', app.semantic_start({'stages': ['themes']}))
        app.current_run = {'run_id': 'a' * 32}
        with patch('telegram_wrapped.core.semantic_jobs.enqueue', return_value='b' * 32) as enqueue:
            result = app.semantic_start({'stages': ['events'], 'assignments': {'events': 'local'}})
        self.assertEqual(result['revision_id'], 'b' * 32)
        enqueue.assert_called_once_with(app.repository, 'a' * 32, assignments={'events': 'local'}, stages=['events'], force=False)

    def test_cached_full_run_enqueues_semantics_without_repeating_analysis(self):
        from pathlib import Path
        app = LocalApplication()
        app.repository = object()
        app.path = Path('C:/synthetic/chat.json')
        app.source = {'chats': [{'id': '5', 'participants': [{'id': 'owner'}]}]}
        with patch.dict('os.environ', {'TW_IMPORT_ROOT': 'C:/synthetic'}), \
             patch('telegram_wrapped.core.worker.enqueue_analysis', return_value={'id': None, 'phase': 'completed', 'run_id': 'a' * 32}), \
             patch('telegram_wrapped.core.semantic_jobs.enqueue', return_value='b' * 32) as enqueue:
            result = app.start({'chat_id': '5', 'owner_id': 'owner', 'semantic_assignments': {'themes': 'm'}})
        self.assertTrue(result['started'])
        enqueue.assert_called_once_with(app.repository, 'a' * 32, assignments={'themes': 'm'})

    def test_unavailable_semantic_queue_does_not_block_ordinary_start(self):
        from pathlib import Path
        app = LocalApplication()
        app.repository = object()
        app.path = Path('C:/synthetic/chat.json')
        app.source = {'chats': [{'id': '5', 'participants': [{'id': 'owner'}]}]}
        with patch.dict('os.environ', {'TW_IMPORT_ROOT': 'C:/synthetic'}), \
             patch('telegram_wrapped.core.worker.enqueue_analysis', return_value={'id': 'a' * 32, 'phase': 'queued'}), \
             patch('telegram_wrapped.core.semantic_jobs.attach', side_effect=RuntimeError('private detail')):
            result = app.start({'chat_id': '5', 'owner_id': 'owner'})
        self.assertTrue(result['started'])
        self.assertEqual(app.job['phase'], 'queued')
        self.assertTrue(app.semantic_notice)
        self.assertNotIn('private detail', app.semantic_notice)

    def test_export_does_not_leak_semantic_quotes_hidden_in_labels(self):
        run = {'metrics': {'i7': {'status': 'partial', 'details': {'items': [{'quote': 'secret quote', 'label': 'secret quote', 'explanation': 'secret quote'}]}}}}
        self.assertNotIn('secret quote', render_json(run))

if __name__ == '__main__': unittest.main()
