"""Synthetic PostgreSQL/worker integration; set TW_TEST_DATABASE_URL to an isolated DB."""
import json
import os
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path


@unittest.skipUnless(os.environ.get('TW_TEST_DATABASE_URL'), 'requires isolated synthetic PostgreSQL')
class WorkerIntegration(unittest.TestCase):
    def test_three_personal_chats_persist_134_metrics_and_compare(self):
        from telegram_wrapped.analytics.models import AnalysisConfig, CoverageWindow
        from telegram_wrapped.core.comparison import compute_comparison
        from telegram_wrapped.core.postgres import Repository
        from telegram_wrapped.core.worker import enqueue_analysis, process_job

        repo = Repository(os.environ['TW_TEST_DATABASE_URL'])
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = datetime(2027, 1, 1, tzinfo=timezone.utc)
        namespace = 'synthetic-' + uuid.uuid4().hex
        entries = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for i in range(1, 4):
                chat = str(i)
                source = {'id': i, 'name': 'Synthetic chat', 'username': f'synthetic_friend_{i}', 'type': 'personal_chat', 'messages': [
                    {'id': 1, 'type': 'message', 'date_unixtime': '1768000000', 'from': 'Owner', 'from_id': 'owner', 'text': 'hello'},
                    {'id': 2, 'type': 'message', 'date_unixtime': '1768000060', 'from': 'Friend', 'from_id': f'friend{i}', 'text': 'hello back'},
                ]}
                path = root / f'chat{i}.json'
                path.write_text(json.dumps(source), encoding='utf-8')
                config = AnalysisConfig(timezone='UTC', period_start=start, period_end=end, owner_id='owner', mode='written',
                    chat_coverage={chat: CoverageWindow(start, end, complete=True)})
                queued = enqueue_analysis(repo, root, path.name, chat, config, account_namespace=namespace)
                job = repo.claim('synthetic-test')
                self.assertEqual(job['id'], queued['id'])
                self.assertTrue(process_job(repo, job, 'synthetic-test', root))
                completed = repo.get_job(job['id'])
                self.assertEqual(completed['phase'], 'completed')
                run = repo.get_run(completed['run_id'])
                features = repo.get_features(completed['run_id'])
                self.assertEqual(len(run['metrics']), 134)
                history_row = next(entry for entry in repo.list_runs() if entry['id'] == completed['run_id'])
                self.assertEqual(history_row['chat_username'], f'synthetic_friend_{i}')
                self.assertTrue(features['coverage_complete'])
                entries.append({'run': run, 'features': features})
        snapshot = compute_comparison(entries)
        self.assertEqual(snapshot['cohort_size'], 3)
        self.assertEqual(snapshot['status'], 'computed')
        self.assertEqual(snapshot['exclusions'], [])


if __name__ == '__main__':
    unittest.main()
