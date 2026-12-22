#!/usr/bin/env python3
"""alignment 継続 publish（night_sync.alignment_publish）の汎用テスト。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import night_sync  # noqa: E402

AGENT = "example-agent"


class AlignmentPublishTest(unittest.TestCase):
    def _setup(self, td: str, synthesis: str = "old synthesis\n" * 200):
        repo = Path(td) / "repo"
        home = Path(td) / "home"
        dest = repo / f"agents/{AGENT}/alignment/SYNTHESIS.md"
        dest.parent.mkdir(parents=True)
        dest.write_text(synthesis, encoding="utf-8")
        src = home / night_sync.ALIGNMENT_SOURCE_REL
        src.parent.mkdir(parents=True)
        return repo, home, src, dest

    def test_no_source_and_no_diff(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td)
            self.assertEqual(
                night_sync.alignment_publish(repo, home, AGENT,
                                             "up-to-date")["action"],
                "skip-no-source")
            src.write_bytes(dest.read_bytes())
            self.assertEqual(
                night_sync.alignment_publish(repo, home, AGENT,
                                             "up-to-date")["action"], "ok")

    def test_skip_when_pull_not_clean(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td)
            src.write_text("new synthesis\n" * 200, encoding="utf-8")
            result = night_sync.alignment_publish(repo, home, AGENT,
                                                  "not-ff")
            self.assertEqual(result["action"], "skip-pull-not-clean")
            self.assertTrue(result["needs_agent"])
            self.assertIn("old synthesis", dest.read_text(encoding="utf-8"))
            # ローカル ahead も同様に止める（ahead 全 commit の巻き込み防止）
            result = night_sync.alignment_publish(repo, home, AGENT,
                                                  "ahead")
            self.assertEqual(result["action"], "skip-pull-not-clean")
            self.assertTrue(result["needs_agent"])
            self.assertIn("old synthesis", dest.read_text(encoding="utf-8"))

    def test_publish_ingests_and_calls_scoped_publish(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td)
            src.write_text("new synthesis\n" * 200, encoding="utf-8")
            calls = []
            result = night_sync.alignment_publish(
                repo, home, AGENT, "pulled",
                publish_fn=lambda: calls.append(1) or
                {"action": "cycle-done"})
            self.assertEqual(result["action"], "published")
            self.assertFalse(result["needs_agent"])
            self.assertEqual(calls, [1])
            self.assertIn("new synthesis", dest.read_text(encoding="utf-8"))

    def test_shrink_guard_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td)
            src.write_text("tiny\n", encoding="utf-8")
            result = night_sync.alignment_publish(
                repo, home, AGENT, "up-to-date",
                publish_fn=lambda: self.fail("publish must not run"))
            self.assertEqual(result["action"], "blocked")
            self.assertTrue(result["needs_agent"])
            self.assertIn("old synthesis", dest.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
