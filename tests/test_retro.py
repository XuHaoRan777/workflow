import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from cli import retro


class GateStatsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.history = self.root / ".git/workflow/history.jsonl"
        self.history.parent.mkdir(parents=True)
        self.start = dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc)

    def at(self, minute):
        return self.start + dt.timedelta(minutes=minute)

    def log(self, minute, **changes):
        entry = dict(at=self.at(minute).isoformat(), worktree="dev", gate="api", command="check",
                     fingerprint="one", seconds=10, status="passed")
        with self.history.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({**entry, **changes}) + "\n")

    def stats(self):
        return retro.gate_stats(self.root, [(self.start, self.at(10)), (self.at(20), self.at(30))])

    def test_counts_only_consecutive_passes_per_gate_and_worktree(self):
        self.log(1)
        self.log(2, worktree="other")
        self.log(3, gate="ui")
        self.log(4, seconds=7)
        self.log(5, status="failed")
        self.log(6)
        self.log(7, command="check --strict")
        self.log(8, fingerprint="two", command="check --strict")
        self.assertEqual(self.stats(), (77, 1, 7))

    def test_missing_history_gaps_and_partial_records(self):
        self.assertIsNone(self.stats())
        self.log(0, worktree=None, seconds=9)
        self.log(1, command=None)
        self.log(2, command=None)
        self.log(3)
        self.log(15, status="failed")
        self.log(21)
        with self.history.open("a", encoding="utf-8") as stream:
            stream.write('{"at":')
        self.assertEqual(self.stats(), (49, 0, 0))
