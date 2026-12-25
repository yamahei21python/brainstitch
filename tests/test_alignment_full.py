"""alignment_summary 生成物が全文・fenceなしであることのテスト。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import link_render  # noqa: E402
import night_sync  # noqa: E402


class AlignmentFullTest(unittest.TestCase):
    def test_render_summary_is_full_without_fence(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            agent = repo / "agents" / "TestAgent"
            (agent / "alignment").mkdir(parents=True)
            (agent / "memory" / "sources").mkdir(parents=True)
            (agent / "memory" / "sources" / "recent.md").write_text("r\n")
            (agent / "memory" / "sources" / "index.md").write_text("i\n")
            full = "# synthesis\n" + ("本文行\n" * 3000)
            (agent / "alignment" / "SYNTHESIS.md").write_text(
                full, encoding="utf-8")
            link_render.render(repo, "TestAgent")
            out = (repo / "build" / "SUMMARY.TestAgent.md").read_bytes()
            self.assertEqual(out, full.encode("utf-8"))
            self.assertNotIn(b"memory-data", out)

    def test_core_keys_include_alignment(self):
        self.assertIn("alignment_summary", night_sync.CORE_KEYS)


if __name__ == "__main__":
    unittest.main()
