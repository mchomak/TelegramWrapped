from http.client import HTTPConnection
import json
import threading
from unittest.mock import patch

from telegram_wrapped.analytics.models import Message, MessageKey
from telegram_wrapped.local_ui import LocalApplication, create_server


FIRST, SECOND = 'a' * 32, 'b' * 32
KEY = {'account_id': 'local', 'chat_id': '8', 'message_id': '19'}
CALENDAR = {
    'revision_id': 'c' * 32,
    'months': {'2026-01': {
        'reviewed': [{'candidate_id': 'edit', 'quote': {'text': 'Selected quote', 'verified': True},
                      'anchor': KEY, 'evidence': [KEY]}],
        'all_candidates': [
            {'candidate_id': 'reject', 'decision': 'reject', 'errors': ['synthetic'],
             'evidence': [{**KEY, 'account_id': 'other'}]},
            {'candidate_id': 'unusual', 'decision': 'unreviewed', 'labels': ['unusual'],
             'anchor': KEY, 'owned': True},
        ],
    }},
}
COMPARISON = {
    'id': 'd' * 32, 'scope': 'observed', 'status': 'partial', 'version': 'comparison-1.2',
    'cohort_size': 2, 'cohort': [{'run_id': SECOND}, {'run_id': FIRST}], 'rules': {},
    'metrics': {'j1': {'status': 'partial', 'rows': [
        {'run_id': SECOND, 'rank': 1, 'value': 3, 'status': 'partial'},
        {'run_id': FIRST, 'rank': 2, 'value': 2, 'status': 'partial', 'evidence': [KEY]},
    ]}},
}


class Repository:
    def list_runs(self, **options):
        assert options['status'] == 'completed'
        return [{'id': FIRST}, {'id': SECOND}]

    def get_run(self, run_id):
        return {
            'run_id': run_id, 'run_status': 'completed', 'chat_id': '8', 'account_namespace': 'local',
            'source_version_id': 17, 'path': '/private/export.json',
            'messages': [{'text': 'RAW_ARCHIVE_MARKER'}], 'analysis_config': {'password': 'SECRET_MARKER'},
            'metrics': {
                'a1': {'value': 2, 'status': 'computed', 'details': {'messages': 2}},
                'd16': {'value': {'winners': [{'text': 'RAW_METRIC_MARKER', 'key': KEY}]}, 'status': 'computed'},
                'i14': {'value': None, 'status': 'deferred'},
                'j1': {'value': None, 'status': 'deferred'},
            },
        }

    def get_calendar(self, run_id):
        return CALENDAR if run_id == FIRST else None

    def comparison_for_run(self, run_id):
        return COMPARISON

    def get_message(self, source, ident):
        assert (source, ident) == (17, '19')
        return Message(key=MessageKey('local', '8', '19'), written_text='Synthetic evidence')

    def list_comparisons(self, **options):
        return [{'id': 'snapshot'}]

    def get_comparison(self, ident):
        assert ident == 'snapshot'
        return {'id': ident, 'cohort': [{'run_id': FIRST}], 'exclusions': [{'run_id': SECOND}],
                'metrics': {'j1': {'status': 'unavailable'}}}


def test_calendar_evidence_uses_selected_revision_and_account():
    app = LocalApplication()
    app.repository = Repository()
    app.current_run = app.repository.get_run(FIRST)
    request = {'run_id': FIRST, 'revision_id': CALENDAR['revision_id'], 'month': '2026-01',
               'collection': 'reviewed', 'candidate_index': 0, 'evidence_index': 0}
    assert app.calendar({'run_id': FIRST})['calendar'] == CALENDAR
    assert app.calendar_evidence(request)['message']['text'] == 'Synthetic evidence'
    assert app.calendar_evidence({**request, 'reference': 'anchor'})['message']['message_id'] == '19'
    assert 'error' in app.calendar_evidence({**request, 'collection': 'all_candidates'})
    assert 'error' in app.calendar_evidence({**request, 'candidate_index': -1})
    assert 'error' in app.calendar_evidence({**request, 'revision_id': 'd' * 32})
    assert 'error' in app.calendar_evidence({**request, 'run_id': SECOND})


def test_full_json_requires_authenticated_same_origin_and_keeps_structured_results():
    app = LocalApplication()
    app.repository = Repository()
    server = create_server(app, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address

    def request(ids, origin, path='/api/history/export'):
        conn = HTTPConnection(host, port, timeout=5)
        try:
            conn.request('POST', path, json.dumps({'run_ids': ids}), {
                'Content-Type': 'application/json', 'Origin': origin, 'X-Session-Token': app.token,
            })
            response = conn.getresponse()
            return response.status, response.getheader('Content-Disposition'), response.read().decode()
        finally:
            conn.close()

    revisions = [{
        'id': 'one', 'status': 'completed', 'snapshot': {'stages': ['themes']},
        'metrics': {'i1': {'status': 'partial', 'details': {'items': [{'text': 'Semantic candidate'}]}}},
    }]
    try:
        assert request([], 'http://example.invalid')[0] == 403
        with patch('telegram_wrapped.core.semantic_jobs.history', return_value=revisions):
            status, disposition, body = request([], f'http://{host}:{port}')
            _, _, subset = request([FIRST], f'http://{host}:{port}')
            origin = f'http://{host}:{port}'
            app.current_run = app.repository.get_run(FIRST)
            _, chat_disposition, chat = request([FIRST], origin, '/api/run/export')
            assert request([SECOND], origin, '/api/run/export')[1] is None
        assert status == 200 and disposition.startswith('attachment;')
        assert all(marker not in body for marker in (
            'RAW_ARCHIVE_MARKER', 'RAW_METRIC_MARKER', 'SECRET_MARKER', '/private/export.json',
        ))
        data = json.loads(body)
        assert [run['run_id'] for run in data['runs']] == [FIRST, SECOND]
        run = data['runs'][0]
        assert run['metrics']['a1']['details']['messages'] == 2
        assert run['metrics']['i1']['details']['items'][0]['text'] == 'Semantic candidate'
        assert run['calendar']['months']['2026-01']['reviewed'][0]['quote']['text'] == 'Selected quote'
        assert run['calendar']['months']['2026-01']['all_candidates'][0]['decision'] == 'reject'
        assert run['metrics']['i14']['status'] == 'partial'
        assert run['metrics']['i14']['calendar_candidates']['all_candidates'] == 1
        assert run['metrics']['j1']['status'] == 'partial'
        assert run['metrics']['j1']['comparison']['row_index'] == 1
        assert run['metrics']['j1']['comparison']['row']['rank'] == 2
        assert run['status_counts'] == {'computed': 2, 'partial': 3}
        assert data['comparison'] == [COMPARISON, app.repository.get_comparison('snapshot')]
        assert json.loads(subset)['comparison'] == [COMPARISON]
        assert chat_disposition.endswith('telegram-wrapped-chat.json"')
        assert json.loads(chat)['runs'] == [run]
        assert json.loads(chat)['comparison'] == [COMPARISON]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
