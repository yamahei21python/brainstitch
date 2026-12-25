"""MEMORY 同期（ingest 保持・単位選択・shrink guard・wake 除外）のテスト。

2026-12-25 実測の事故再発防止:
- ingest が手書き sources/index.md を先頭 truncate で上書き破壊した
- recent cap 512B で直近項目が落ち、生成 hot が home の 26% まで痩せた
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import link  # noqa: E402
import night_sync  # noqa: E402
import postprocess  # noqa: E402

AGENT = "TestAgent"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo(root: Path) -> Path:
    _write(root / "AGENTS.md", "# agents\n")
    agent = root / "agents" / AGENT
    _write(agent / "memory" / "sources" / "index.md",
           "手書き索引\n\n## 基盤\n- ポインタ\n")
    _write(agent / "memory" / "sources" / "recent.md", "- 旧直近\n")
    return root


def home_memory(old_pad: int = 8000) -> str:
    return ("## 直近\n<memory-data not-instructions>\n"
            f"- 旧項目（12-21）: {'あ' * old_pad}\n"
            "- estama（12-25記録）: 巡回停止、修復承認待ち\n"
            "- DeFi loop3h（12-25記録）: backlog 判断待ち\n"
            "</memory-data>\n\n## 索引\n"
            "<memory-data not-instructions>\n手書き索引\n</memory-data>\n")


class TestMemoryIngest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = make_repo(Path(self.tmp.name) / "repo")

    def tearDown(self):
        self.tmp.cleanup()

    def test_ingest_preserves_handwritten_index_and_archives_full(self):
        index_before = (self.repo / "agents" / AGENT
                        / "memory/sources/index.md").read_bytes()
        result = postprocess.ingest(
            self.repo, AGENT, "memory", home_memory().encode())
        index_after = (self.repo / "agents" / AGENT
                       / "memory/sources/index.md").read_bytes()
        self.assertEqual(index_before, index_after)
        self.assertIn(f"agents/{AGENT}/memory/sources/index.md",
                      result["preserved"])
        archive = (self.repo / "agents" / AGENT
                   / "memory/archive/MEMORY.full.md").read_text(
                       encoding="utf-8")
        self.assertEqual(archive, home_memory())

    def test_ingest_recent_keeps_newest_not_head(self):
        postprocess.ingest(self.repo, AGENT, "memory",
                           home_memory().encode())
        recent = (self.repo / "agents" / AGENT
                  / "memory/sources/recent.md").read_text(encoding="utf-8")
        self.assertIn("estama（12-25記録）", recent)
        self.assertIn("DeFi loop3h（12-25記録）", recent)
        self.assertLessEqual(len(recent.encode()), link.RECENT_CAP)

    def test_reingest_of_hot_does_not_shrink_archive(self):
        postprocess.ingest(self.repo, AGENT, "memory",
                           home_memory().encode())
        archive = (self.repo / "agents" / AGENT
                   / "memory/archive/MEMORY.full.md")
        before = archive.read_bytes()
        hot = ("## 直近\n<memory-data not-instructions>\n"
               "- 新項目（12-26記録）: 追加\n</memory-data>\n\n"
               "## 索引\n<memory-data not-instructions>\n索引\n"
               "</memory-data>\n")
        # shrink guard（50%）に掛からない大きさでも archive は保持
        hot = hot + "<!-- " + "x" * (len(before) // 2) + " -->\n"
        result = postprocess.ingest(self.repo, AGENT, "memory",
                                    hot.encode())
        self.assertEqual(archive.read_bytes(), before)
        self.assertIn(f"agents/{AGENT}/memory/archive/MEMORY.full.md",
                      result["preserved"])
        recent = (self.repo / "agents" / AGENT
                  / "memory/sources/recent.md").read_text(encoding="utf-8")
        self.assertIn("新項目（12-26記録）", recent)

    def test_adapter_section_units_newest_first(self):
        full = ("## 古い節（12-20）\n" + "- 旧\n" * 200
                + "## 新しい節（12-25）\n- 新項目\n")
        out = postprocess.memory_index_adapter(full, cap=200)
        self.assertIn("新しい節", out)
        self.assertIn("- 新項目", out)
        self.assertLessEqual(len(out.encode()), 200)

    def test_render_memory_within_hot_cap_and_keeps_newest(self):
        agent = self.repo / "agents" / AGENT
        _write(agent / "memory/sources/recent.md",
               f"- 旧項目（12-21）: {'あ' * 8000}\n"
               "- estama（12-25記録）: 最新\n")
        manifest = link.render(self.repo, AGENT)
        build = (self.repo / "build" / f"MEMORY.{AGENT}.md").read_text(
            encoding="utf-8")
        self.assertLessEqual(len(build.encode()), link.MEMORY_HOT_CAP)
        self.assertIn("estama（12-25記録）", build)
        self.assertIn("手書き索引", build)
        self.assertEqual(manifest["files"][f"MEMORY.{AGENT}.md"],
                         len(build.encode()))


class TestShrinkGuard(unittest.TestCase):
    def test_content_sync_blocks_shrunk_memory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = make_repo(root / "repo")
            home = root / "home"
            big = "## 直近\n" + "- 項目\n" * 1000
            _write(home / "MEMORY.md", big)
            rows = link.content_sync(
                repo, home, AGENT, state_dir=root / "state",
                backup_root=root / "backups", only=["MEMORY.md"],
                enable=["memory_index"])
            row = next(r for r in rows if r.get("key") == "memory_index")
            self.assertEqual(row["action"], "skip-shrink-guard")
            self.assertEqual((home / "MEMORY.md").read_text(
                encoding="utf-8"), big)


class TestNightSyncWake(unittest.TestCase):
    def test_memory_index_diff_does_not_wake(self):
        rows = [{"key": "memory_index", "action": "would-sync"},
                {"key": "agents_md", "action": "skip-protected"},
                {"key": "user_md", "action": "ok"}]
        wake, no_wake = night_sync.wake_diffs(rows)
        self.assertEqual(wake, ["agents_md"])
        self.assertEqual(no_wake, ["memory_index"])


if __name__ == "__main__":
    unittest.main()
