import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from dataset import read_slice
from experiments import LIMITS, VARIANTS, validate
from run_pilot import Ledger, prepare, run_variant


ROWS = [
    {"id": 10, "type": "message", "date": "2026-10-31T23:59:59", "from_id": "id1", "text": "old"},
    {"id": 11, "type": "message", "date": "2026-11-01T00:00:00", "from_id": "id1",
     "from": "Example Alice", "text": ["Example Alice: ", {"type": "bold", "text": "Фраза"}]},
    {"id": 12, "type": "message", "date": "2026-11-01T00:01:00", "from_id": "id2",
     "reply_to_message_id": 11, "local_asr": {"status": "completed", "text": "Голосовая фраза"},
     "reactions": [{"emoji": "👍", "count": 2}]},
    {"id": 13, "type": "message", "date": "2026-11-02T00:01:00", "from_id": "id1",
     "text": "Ещё раз", "local_asr": {"status": "failed", "text": "bad"}},
    {"id": 14, "type": "message", "date": "2026-12-01T00:00:00", "from_id": "id1", "text": "new"},
]


class PilotTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        source = self.directory / "fixture.json"
        source.write_text(json.dumps({"id": 123, "type": "personal_chat", "messages": ROWS}))
        self.data = read_slice(source, "2026-11")
        self.rows, self.sessions, self.jobs = prepare(self.data, VARIANTS)

    def test_same_slice_all_variants(self):
        self.assertEqual(self.data.manifest["message_count"], 3)
        self.assertEqual(self.data.manifest["completed_asr_sent"], 1)
        self.assertEqual(self.rows[2]["r"], 1)
        self.assertEqual(self.rows[1]["w"], "P1: Фраза")
        self.assertNotIn("s", self.rows[3])
        for _, stages, _ in self.jobs:
            self.assertEqual(set.union(*(allowed for _, _, allowed, _ in stages)), {1, 2, 3})
            for _, prompt, _, _ in stages:
                self.assertNotIn("Example Alice", prompt)
                self.assertNotIn("id1", prompt)
        self.assertNotIn('"rx":', self.jobs[0][1][0][1])
        self.assertIn('"rx":[["👍",2]]', self.jobs[4][1][0][1])

    def test_budget_and_usage_are_recorded(self):
        variant, stages, _ = self.jobs[0]
        ledger = Ledger(self.directory / "ledger.json", Decimal("0.00001"))
        destination = self.directory / "variant.json"
        with patch("run_pilot.call") as request:
            result = run_variant(ledger, "fake", variant, stages, self.rows, self.sessions, destination)
        self.assertEqual(result["error"], "budget_limit")
        request.assert_not_called()
        ledger.budget = Decimal("1.00")
        raw = {"i2": [], "i3": []}
        response = {"choices": [{"message": {"content": json.dumps(raw)}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 500, "prompt_cache_hit_tokens": 100, "completion_tokens": 50}}
        with patch("run_pilot.call", return_value=(response, 0.1)):
            result = run_variant(ledger, "fake", variant, stages, self.rows, self.sessions, destination)
        self.assertEqual(result["report"], raw)
        self.assertEqual(ledger.records[0]["input_miss"], 400)
        self.assertGreater(ledger.records[0]["without_cache_peak_usd"], ledger.records[0]["estimated_peak_usd"])

    def test_two_stage_exercises_reduction(self):
        variant, stages, _ = self.jobs[6]
        ledger = Ledger(self.directory / "ledger.json", Decimal("1.00"))
        raw = {"i2": [{"title": "Тема", "summary": "Контекст", "evidence": [1, 2]}], "i3": []}
        response = {"choices": [{"message": {"content": json.dumps(raw)}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 500, "completion_tokens": 50}}
        with patch("run_pilot.call", return_value=(response, 0.1)) as request:
            result = run_variant(ledger, "fake", variant, stages, self.rows, self.sessions,
                                 self.directory / "variant.json")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(request.call_count, 2)
        self.assertIn('"evidence_days":["01"]', request.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
