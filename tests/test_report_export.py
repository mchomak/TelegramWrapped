import json
import tempfile
import unittest
from pathlib import Path
from html.parser import HTMLParser

from telegram_wrapped.report_export import portable_result, render_html, render_json, write_exports


class ReportExportTests(unittest.TestCase):
    def test_html_summary_matches_portable_json_and_escapes_values(self):
        run = {'metrics': {'a1': {'status': 'partial', 'value': 0}},
               'period': {'start': '2026-01-01', 'end': '2027-01-01'},
               'timezone': '<script>danger</script>',
               'coverage_declaration': {'complete': False, 'start': None},
               'source_manifest': {'sources': [{'sha256': 'a'*64, 'path': 'C:/secret/file'}]},
               'status_counts': {'partial': 1}}
        data, page = json.loads(render_json(run)), render_html(run)
        self.assertEqual(data['coverage_declaration']['complete'], False)
        self.assertIn('2026-01-01', page)
        self.assertIn('&lt;script&gt;danger&lt;/script&gt;', page)
        self.assertNotIn('<script>danger</script>', page)
        self.assertIn('a'*64, page)
        self.assertNotIn('C:/secret/file', page)
        self.assertIn('partial', page)
        self.assertIn('Не указано', render_html({'metrics': {}}))

    def test_private_run_configuration_never_leaves_portable_export(self):
        run = {'metrics': {'a1': {'status': 'partial', 'value': 0}},
               'lexical_snapshot': {'person_aliases': {'PRIVATE_ALIAS': 'PRIVATE_PERSON'}},
               'analysis_config': {'owner_id': 'PRIVATE_OWNER'},
               'coverage': {'status': 'unknown', 'start': None, 'end': None}}
        for content in (render_json(run), render_html(run)):
            self.assertNotIn('PRIVATE_ALIAS', content)
            self.assertNotIn('PRIVATE_PERSON', content)
            self.assertNotIn('PRIVATE_OWNER', content)
        self.assertEqual(portable_result(run)['coverage']['status'], 'unknown')

    def test_saved_definition_is_rendered_safely_without_catalog_access(self):
        run = {'metrics': {'a1': {'metric_id': 'a1', 'name': 'Название',
               'definition': '<script>alert(1)</script>', 'value': 1, 'status': 'partial'},
               'z999': {'metric_id': 'z999', 'definition': None, 'value': None, 'status': 'unknown'}}}
        page = render_html(run)
        self.assertIn('Методика:', page)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', page)
        self.assertNotIn('<script>alert(1)</script>', page)
        self.assertEqual(json.loads(render_json(run))['metrics']['a1']['definition'], '<script>alert(1)</script>')

    def setUp(self):
        self.run = {
            'schema_version': 1, 'run_id': '../../unsafe', 'generated_at': '2026-12-27',
            'source_manifest': {'sha256': 'abc', 'path': r'C:\private\result.json'},
            'metrics': {
                'a1': {'metric_id': 'a1', 'value': 0, 'units': 'messages', 'status': 'partial',
                       'warnings': ['unknown'], 'coverage': None},
                'd16': {'metric_id': 'd16', 'value': {'characters': 15, 'winners': [
                    {'text': 'PRIVATE MESSAGE', 'media_path': r'C:\private\voice.ogg', 'count': 1}]},
                    'status': 'computed', 'units': 'characters'},
                'f1': {'metric_id': 'f1', 'value': {'<img src=x onerror=alert(1)>': 3},
                       'status': 'computed', 'units': 'words'},
                'i1': {'metric_id': 'i1', 'value': None, 'status': 'deferred', 'units': 'unknown'}},
            'participants': [{'name': 'Alice', 'id': 'a'}],
        }

    def test_shared_data_is_valid_and_html_escapes_without_external_scripts(self):
        model = portable_result(self.run)
        payload = render_json(self.run)
        html = render_html(self.run)
        self.assertEqual(json.loads(payload), model)
        self.assertEqual(model['metrics']['a1']['value'], 0)
        self.assertIsNone(model['metrics']['i1']['value'])
        self.assertNotIn('PRIVATE MESSAGE', payload + html)
        self.assertNotIn('C:\\private', payload + html)
        self.assertNotIn('<img src=x onerror=alert(1)>', html)
        self.assertIn('&lt;img src=x onerror=alert(1)&gt;', html)
        self.assertNotIn('innerHTML', html)
        self.assertNotIn('https://', html)
        self.assertIn('deferred', html)

    def test_share_excludes_names_and_lexical_tops(self):
        data = render_json(self.run, share=True)
        self.assertNotIn('Alice', data)
        self.assertNotIn('onerror', data)
        self.assertEqual(json.loads(data)['metrics']['a1']['value'], 0)

    def test_share_real_registry_strips_identifiers_in_all_metrics(self):
        from datetime import datetime, timezone
        from telegram_wrapped.analytics.models import Message, MessageKey
        from telegram_wrapped.analytics.context import AnalysisContext
        from telegram_wrapped.analytics.registry import compute_all
        message = Message(MessageKey('ACCOUNT_MARKER', 'CHAT_MARKER', 99),
                          actor_id='ACTOR_MARKER', timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
                          timestamp_precision='second', written_text='secretmarker secretmarker')
        metrics = compute_all(AnalysisContext.from_messages([message]))
        result = render_json({'metrics': metrics, 'participants': ['NAME_MARKER']}, share=True)
        self.assertEqual(len(json.loads(result)['metrics']), 134)
        for marker in ('ACCOUNT_MARKER', 'CHAT_MARKER', 'ACTOR_MARKER', 'secretmarker', 'NAME_MARKER'):
            self.assertNotIn(marker, result)

    def test_voice_ties_from_registry_preserved_without_raw_messages(self):
        from datetime import datetime, timezone
        from telegram_wrapped.analytics.models import Message, MessageKey
        from telegram_wrapped.analytics.context import AnalysisContext
        from telegram_wrapped.analytics.registry import compute_all
        messages = [Message(MessageKey(None, 'chat', i), actor_id='a',
                    timestamp=datetime(2026, 1, 1, 0, 0, i, tzinfo=timezone.utc), timestamp_precision='second',
                    message_type='voice_message', duration_seconds=10, written_text='PRIVATE BODY') for i in (1, 2)]
        metrics = compute_all(AnalysisContext.from_messages(messages))
        data = portable_result({'metrics': metrics, 'messages': [{'text': 'PRIVATE BODY'}]})
        self.assertEqual(len(data['metrics']['c4']['value']['messages']), 2)
        self.assertNotIn('messages', {k: v for k, v in data.items() if k != 'metrics'})
        self.assertNotIn('PRIVATE BODY', json.dumps(data))
        self.assertIn('omitted', data['metrics']['f17']['export_notice'])
        self.assertNotIn('???', portable_result({'metrics': metrics}, share=True)['export_notice'])

    def test_nonfinite_numbers_become_null_and_exports_do_not_overwrite(self):
        self.run['metrics']['a1']['value'] = float('nan')
        self.assertIsNone(json.loads(render_json(self.run))['metrics']['a1']['value'])
        with tempfile.TemporaryDirectory() as folder:
            first = write_exports(self.run, folder)
            second = write_exports(self.run, folder)
            self.assertNotEqual(first, second)
            self.assertTrue(all(p.parent == Path(folder) and p.is_file() for p in first + second))
            self.assertEqual(json.loads(first[0].read_text(encoding='utf-8')),
                             json.loads(render_json(self.run)))

    def test_large_ties_are_compact_and_html_matches_json(self):
        class MetricParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.inside = False
                self.text = []
            def handle_starttag(self, tag, attrs):
                if tag == 'pre':
                    self.inside = True
            def handle_endtag(self, tag):
                if tag == 'pre':
                    self.inside = False
            def handle_data(self, data):
                if self.inside:
                    self.text.append(data)

        dangerous = '</pre><script>alert("unsafe")</script>&'
        ties = [{'key': {'chat_id': 'synthetic', 'message_id': n}, 'note': dangerous}
                for n in range(500)]
        run = {'metrics': {'d12': {'metric_id': 'd12', 'value': {'ties': ties},
                                   'status': 'partial', 'evidence': ties}}}
        payload = render_json(run)
        page = render_html(run)
        parser = MetricParser()
        parser.feed(page)
        self.assertEqual(json.loads(''.join(parser.text)), json.loads(payload)['metrics']['d12'])
        self.assertEqual(len(json.loads(payload)['metrics']['d12']['value']['ties']), 500)
        self.assertNotIn(dangerous, page)
        self.assertNotIn('innerHTML', page)
        # Compact text should not inflate every nested row with indentation.
        self.assertLess(len(payload), len(json.dumps(json.loads(payload), ensure_ascii=False, indent=2)) * .8)


