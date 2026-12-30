"""Opt-in synthetic browser E2E: python tests/test_semantic_ui_browser.py.

Set TW_SEMANTIC_E2E_LIVE=1 to use installed profiles and the real GPU runtime.
The default fake runtime never loads a model. Uses only the dedicated test DB.
"""
import json
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

DSN = 'postgresql://postgres@127.0.0.1:57710/semantic_test'


def wait_for_worker(predicate, failed, errors, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if failed.is_set():
            raise RuntimeError('Synthetic worker failed at ' + errors[0])
        if predicate():
            return
        failed.wait(.2)
    raise TimeoutError('Synthetic worker did not reach the expected state')


class FakeRuntime:
    def count(self, profile, text):
        return len(text) // 10

    def __call__(self, profile, prompt, schema):
        fields = schema['properties']['items']['items']['properties']
        ids = fields['e']['items']['enum']
        themes = 't' in fields
        items = ([{'l': 'синтетическая цитата', 't': 'quote', 'e': [ids[0]]}]
                 if themes else [{'l': 'синтетический план', 'k': 'plan', 's': 'proposed', 'e': [ids[0]]}])
        return {'data': {'items': items}, 'input_tokens': 10, 'output_tokens': 5}

    def close(self):
        pass


def main():
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from playwright.sync_api import sync_playwright, expect
    from telegram_wrapped import local_ui
    from telegram_wrapped.core.postgres import Repository
    from telegram_wrapped.core import worker, semantic_jobs

    schema = 'semantic_browser_' + uuid.uuid4().hex
    with psycopg.connect(DSN, autocommit=True) as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    repo = Repository(make_conninfo(DSN, options='-c search_path=' + schema))
    repo.migrate()
    live = os.environ.get('TW_SEMANTIC_E2E_LIVE') == '1'
    if live:
        from telegram_wrapped.core.semantic_runtime import Runtime, load_profiles
        profiles, runtime = load_profiles(), Runtime()
    else:
        profiles = {'default': 'fake-a', 'overrides': {}, 'models': {
            name: {'id': name, 'sha256': ('061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a' if name == 'fake-a' else name), 'revision': '1', 'quant': 'fake', 'runtime_version': 'fake', 'context': 4096, 'max_tokens': 128}
            for name in ('fake-a', 'fake-b')}}
        runtime = FakeRuntime()
    semantic_jobs.publish_readiness(repo, profiles)
    output = Path(tempfile.mkdtemp(prefix='tw-semantic-browser-screens-'))
    with tempfile.TemporaryDirectory(prefix='tw-semantic-browser-input-') as temporary:
        root = Path(temporary)
        (root / 'result.json').write_text(json.dumps({'id': 5, 'type': 'personal_chat', 'name': 'Synthetic', 'messages': [
            {'id': 1, 'type': 'message', 'date': '2026-01-02T12:00:00', 'from': 'Alice', 'from_id': 'user1', 'text': 'synthetic secret quote'},
            {'id': 2, 'type': 'message', 'date': '2026-01-02T12:01:00', 'from': 'Bob', 'from_id': 'user2', 'text': 'synthetic reply'}]}), encoding='utf-8')
        os.environ['TW_IMPORT_ROOT'] = str(root)
        os.environ['TW_OUTPUT_DIR'] = str(root)
        app = local_ui.LocalApplication()
        app.repository = repo
        server = local_ui.create_server(app, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stop, semantic_go, failed = threading.Event(), threading.Event(), threading.Event()
        errors = []

        def run_workers():
            phase = 'start'
            try:
                while not stop.wait(.1):
                    phase = 'ordinary claim'
                    job = repo.claim('synthetic-browser')
                    if job:
                        phase = 'ordinary process'
                        worker.process_job(repo, job, 'synthetic-browser', root)
                    phase = 'attachment'
                    semantic_jobs._attachments(repo)
                    if semantic_go.is_set():
                        phase = 'semantic claim'
                        revision = semantic_jobs._claim(repo, 'synthetic-browser-semantic')
                        if revision:
                            phase = 'semantic process'
                            semantic_jobs.process_revision(repo, revision, profiles, runtime)
            except Exception as exc:
                errors.append(phase + ': ' + type(exc).__name__)
                failed.set()

        background = threading.Thread(target=run_workers, daemon=True)
        background.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel='chrome', headless=True)
                page = browser.new_page(viewport={'width': 1280, 'height': 900})
                page_errors = []
                page.on('pageerror', lambda error: page_errors.append(str(error)))
                page.route('http://127.0.0.1:8767/pick', lambda route: route.fulfill(status=200, headers={'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*', 'Access-Control-Allow-Methods': 'POST, OPTIONS'}, content_type='application/json', body=json.dumps({'directory': ''})))
                url = 'http://127.0.0.1:' + str(server.server_address[1]) + '/'
                page.goto(url)
                if not live:
                    expect(page.locator('#progress')).to_contain_text('медиана prefill')
                    page.locator('#semantic-model-events').select_option('fake-b')
                    expect(page.locator('#progress')).to_contain_text('измерений для этого файла нет')
                    page.locator('#semantic-model-events').select_option('')
                page.locator('#select').click()
                page.locator('#owner').select_option('user1')
                page.locator('#start').click()
                wait_for_worker(lambda: '142 из 142' in page.locator('#count').inner_text(), failed, errors, 90)
                expect(page.locator('#count')).to_have_text('142 из 142', timeout=90000)
                wait_for_worker(lambda: 'в очереди' in page.locator('#progress').inner_text(), failed, errors, 30)
                expect(page.locator('#progress')).to_contain_text('в очереди', timeout=30000)
                page.evaluate('async () => { clearTimeout(refreshTimer); if (refreshFlight) await refreshFlight; clearTimeout(refreshTimer); }')
                page.close()
                page = browser.new_page(viewport={'width': 1280, 'height': 900})
                page.on('pageerror', lambda error: page_errors.append(str(error)))
                page.goto(url)
                wait_for_worker(lambda: 'в очереди' in page.locator('#progress').inner_text(), failed, errors, 30)
                expect(page.locator('#progress')).to_contain_text('в очереди', timeout=30000)
                row = page.locator('#progress .semantic-history-row').first
                row.get_by_role('button', name='Пауза').click()
                expect(row).to_contain_text('пауза', timeout=10000)
                row.get_by_role('button', name='Продолжить').click()
                expect(row).to_contain_text('в очереди', timeout=10000)
                semantic_go.set()
                def semantic_done():
                    revisions = semantic_jobs.history(repo, app.current_run['run_id'])
                    if revisions and revisions[0]['status'] in ('failed', 'cancelled'):
                        raise RuntimeError('Synthetic semantic revision ended: ' + revisions[0]['status'])
                    return bool(revisions and revisions[0]['status'] == 'completed')
                wait_for_worker(semantic_done, failed, errors, 180)
                expect(page.locator('#progress')).to_contain_text('завершено', timeout=15000)
                page.locator('#progress').screenshot(path=str(output / 'progress.png'))
                if not live:
                    metric = page.locator('#metric-list details.metric:has(.metric-id:text-is("i7"))')
                    metric.locator('summary').click()
                    expect(metric).to_contain_text('synthetic secret quote')
                    expect(metric).to_contain_text('Кандидатов: 1')
                    assert 'Расчёт этого показателя отложен' not in metric.inner_text()
                    assert 'единица измерения не указана' not in metric.inner_text()
                    expect(metric).to_contain_text('требуют проверки')
                    metric.get_by_role('button', name='Показать сообщения').click()
                    expect(metric).to_contain_text('synthetic secret quote')
                    metric.screenshot(path=str(output / 'evidence.png'))
                    metric.get_by_role('button', name='+ Wrapped').click()
                    expect(page.locator('#draft-list')).to_contain_text('i7')
                    page.locator('#semantic-stage-themes').uncheck()
                    page.locator('#semantic-model-events').select_option('fake-b')
                    page.get_by_role('button', name='Запустить для открытого результата').click()
                    expect(page.locator('#progress .semantic-history-row')).to_have_count(2, timeout=15000)
                    expect(page.locator('#progress .semantic-history-row').first).to_contain_text('завершено', timeout=180000)
                    expect(page.locator('#progress .semantic-history-row').first).to_contain_text('события и планы: fake-b')
                    expect(page.locator('#metric-list details.metric:has(.metric-id:text-is("i7"))')).to_contain_text('Частично')
                    assert page.locator('#progress .semantic-history-row').first.get_by_role('button').count() == 1
                    page.locator('#progress').screenshot(path=str(output / 'history-desktop.png'))
                    page.set_viewport_size({'width': 390, 'height': 844})
                    page.locator('#progress').screenshot(path=str(output / 'history-mobile.png'))
                    assert page.locator('#progress').evaluate('(e) => e.getBoundingClientRect().right <= innerWidth')
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), page.evaluate("[...document.querySelectorAll('*')].filter(e=>e.getBoundingClientRect().right>innerWidth+1).slice(0,12).map(e=>[e.tagName,e.id,e.className,e.closest('section')?.id,e.parentElement?.className])")
                    page.set_viewport_size({'width': 1280, 'height': 900})
                page.locator('#export').click()
                expect(page.locator('#export-info')).to_contain_text('Сохранено', timeout=10000)
                reports = list(root.glob('*.html')) + [f for f in root.glob('*.json') if f.name != 'result.json']
                assert len(reports) == 2
                assert all('synthetic secret quote' not in f.read_text(encoding='utf-8') for f in reports)
                page.locator('#reload-history').click()
                page.locator('#history-list button').first.click()
                expect(page.locator('#count')).to_have_text('142 из 142')
                if not live:
                    expect(page.locator('#metric-list details.metric:has(.metric-id:text-is("i7"))')).to_contain_text('Частично', timeout=10000)
                    reopened = page.locator('#metric-list details.metric:has(.metric-id:text-is("i7"))')
                    reopened.locator('summary').click()
                    reopened.get_by_role('button', name='Показать сообщения').click()
                    expect(reopened).to_contain_text('synthetic secret quote')
                    expect(page.locator('#progress .semantic-history-row')).to_have_count(2)
                    from test_comparison import entry
                    from telegram_wrapped.core.comparison import compute_comparison, comparison_html
                    run_id = app.current_run['run_id']
                    a, b = entry(run_id, '5', 10), entry(uuid.uuid4().hex, '6', 10)
                    for item in (a, b):
                        item['run']['account_namespace'] = 'local'
                    for item, topic, chat in ((a, 'travel', '5'), (b, 'work', '6')):
                        ref = {'account_id': 'local', 'chat_id': chat, 'message_id': '1'}
                        item['semantic_metrics'] = {'i1': {'status': 'partial', 'coverage': 1.0, 'method_version': 'synthetic',
                            'details': {'items': [{'topic': topic, 'evidence': [ref]}], 'taxonomy_version': 'semantic-topics-1',
                                        'model_key': 'fake-profile', 'topic_distribution': {topic: 1}}}}
                    snapshot = compute_comparison([a, b])
                    assert snapshot['metrics']['j8']['status'] == 'partial'
                    repo.save_comparison(snapshot)
                    assert '<table' in comparison_html(repo.get_comparison(snapshot['id']))
                    page.locator('#compare-history').click()
                    page.locator('#comparison-result button').first.click()
                    comparison = page.locator('#comparison-result details:has(summary:text-is("j8: Частично"))')
                    comparison.locator('summary').click()
                    expect(comparison).to_contain_text('Путешествия')
                    comparison.get_by_role('button', name='Показать сообщение').first.click()
                    expect(comparison).to_contain_text('synthetic secret quote')
                    comparison.screenshot(path=str(output / 'comparison-j8.png'))
                assert not page_errors, page_errors
                assert not errors, errors
                page.evaluate('async () => { clearTimeout(refreshTimer); if (refreshFlight) await refreshFlight; clearTimeout(refreshTimer); }')
                browser.close()
        finally:
            stop.set()
            background.join(timeout=10)
            server.shutdown()
            server.server_close()
            runtime.close()
    print('Synthetic browser E2E passed; screenshots:', output)
    print('Synthetic schema retained:', schema)


if __name__ == '__main__':
    main()
