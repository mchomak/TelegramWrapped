"""Synthetic-only end-to-end core benchmark; does not read owner data."""
import argparse
import json
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from telegram_wrapped.analytics.models import AnalysisConfig
from telegram_wrapped.core.sources import load_messages
from telegram_wrapped.core.storage import import_source
from telegram_wrapped.core.runner import run_analysis
from telegram_wrapped.report_export import write_exports


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--size', type=int, default=10000)
    args = parser.parse_args()
    if args.size < 1:
        parser.error('size must be positive')
    with tempfile.TemporaryDirectory(prefix='tw-synthetic-benchmark-') as temp:
        root = Path(temp)
        source = root / 'synthetic.json'
        source.write_text(json.dumps({'id': 1, 'type': 'personal_chat', 'messages': [
            {'id': n + 1, 'type': 'message', 'from_id': f'user{n % 2}',
             'date_unixtime': str(1767225600 + n * 19), 'text': 'synthetic message'}
            for n in range(args.size)]}), encoding='utf-8')
        start = time.perf_counter()
        import_source(source, root / 'core.sqlite3', '1')
        imported = time.perf_counter()
        messages = load_messages(source, '1')
        normalized = time.perf_counter()
        metrics = run_analysis(messages, AnalysisConfig(owner_id='user0'))
        calculated = time.perf_counter()
        paths = write_exports({'schema_version': '0.1', 'generated_at': datetime.now(timezone.utc).isoformat(),
                               'metrics': metrics}, root)
        saved = time.perf_counter()
        print(json.dumps({'size': args.size, 'import_seconds': imported-start,
                          'reload_normalize_seconds': normalized-imported,
                          'analytics_seconds': calculated-normalized, 'export_seconds': saved-calculated,
                          'total_seconds': saved-start, 'database_bytes': (root / 'core.sqlite3').stat().st_size,
                          'report_bytes': sum(p.stat().st_size for p in paths),
                          'status_counts': dict(Counter(str(m.status) for m in metrics.values())),
                          'note': 'no media hashing, no RSS, no browser'}, ensure_ascii=False))

if __name__ == '__main__':
    main()
