#!/usr/bin/env python3
"""content-sync 残り3種の有効化判定（2026-12-25）の回帰テスト。

最終形は #122（本人指示・完全統一化）を正とし、agents_md /
alignment_summary / skills_yaml は全agent enabled。#129 の
skills 継続 publish（home→repo）と shrink guard が前提。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import link  # noqa: E402
import night_sync  # noqa: E402

AGENT = "example-agent"


def _skills_yaml(n: int, status: str = "available") -> str:
    lines = ["version: 1", "entries:"]
    for i in range(n):
        lines.append(f"  skill_{i:04d}:")
        lines.append(f"    status: {status}")
    return "\n".join(lines) + "\n"


class ModesDecisionTest(unittest.TestCase):
    def test_sample_agent_all_keys_enabled(self):
        modes = link.load_sync_modes(ROOT, "example-agent")
        for key in ("agents_md", "alignment_summary", "skills_yaml"):
            self.assertTrue(modes[key]["enabled"], key)


class AlignmentShrinkGuardTest(unittest.TestCase):
    def test_truncated_summary_does_not_overwrite_home(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, home = root / "repo", root / "home"
            # 生成元 SYNTHESIS は小さい（SUMMARY は truncate 要約になる）
            src = repo / f"agents/{AGENT}/alignment/SYNTHESIS.md"
            src.parent.mkdir(parents=True)
            src.write_text("# Alignment Synthesis\n短い要約\n",
                           encoding="utf-8")
            fixed = home / night_sync.ALIGNMENT_SOURCE_REL
            fixed.parent.mkdir(parents=True)
            big = "# Alignment Synthesis\n" + "全文の行\n" * 1000
            fixed.write_text(big, encoding="utf-8")
            rows = link.content_sync(
                repo, home, AGENT, state_dir=root / "state",
                backup_root=root / "backups",
                only=["ALIGNMENT_SYNTHESIS.md"],
                enable=["alignment_summary"])
            row = next(r for r in rows
                       if r.get("key") == "alignment_summary")
            self.assertEqual(row["action"], "skip-shrink-guard")
            self.assertEqual(fixed.read_text(encoding="utf-8"), big)


class GeneratedSymlinkHealTest(unittest.TestCase):
    def test_regular_file_people_index_is_evacuated_and_relinked(self):
        """people/groups INDEX の not_symlink は heal で修復する経路。

        state 未登録の実ファイルでも kind=generated + symlink 方式なら
        _heal_generated が ingest 退避 → render → relink する。
        （以前は skip-unswitched-real-file で永久に残っていた）
        """
        from test_memory_sync import make_repo
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = make_repo(root / "repo")
            home = root / "home"
            index = home / "memory" / "people" / "INDEX.md"
            index.parent.mkdir(parents=True)
            index.write_text("# old people index\n", encoding="utf-8")
            rows = link.heal(repo, home, AGENT, state_dir=root / "state",
                             backup_root=root / "backups")
            row = next(r for r in rows
                       if r.get("fixed", "").endswith("memory/people/INDEX.md"))
            self.assertEqual(row["action"], "regenerated-relinked")
            self.assertTrue(index.is_symlink())
            self.assertEqual(index.resolve(),
                             (repo / "build" / f"PEOPLE_INDEX.{AGENT}.md").resolve())
            # 退避されている（内容消失なし）
            backups = list((root / "backups" / "ingest").rglob("INDEX.md"))
            self.assertTrue(any(b.read_text(encoding="utf-8")
                                == "# old people index\n" for b in backups))

    def test_ingest_keys_single_source_matches_sync_keys(self):
        from ingest_keys import (INGEST_HOME_KEY, INGEST_HOME_KEYS,
                                 INGEST_SYNC_KEYS)
        self.assertEqual(
            set(INGEST_SYNC_KEYS),
            {"memory_index", "alignment_summary", "skills_yaml"})
        for key in INGEST_SYNC_KEYS:
            self.assertIn(key, link.SYNC_KEYS.values())
            self.assertTrue(link._SYNC_DEFAULTS[key][1] is False)
        for key, rel in INGEST_HOME_KEY.items():
            self.assertEqual(link.SYNC_KEYS[rel], key)
        self.assertEqual(
            INGEST_HOME_KEYS, frozenset(INGEST_HOME_KEY.values()))


class SkillsPublishTest(unittest.TestCase):
    def _setup(self, td: str, repo_yaml: str | None = None):
        repo, home = Path(td) / "repo", Path(td) / "home"
        dest = repo / f"agents/{AGENT}/config/skills.yaml"
        if repo_yaml is not None:
            dest.parent.mkdir(parents=True)
            dest.write_text(repo_yaml, encoding="utf-8")
        src = home / night_sync.SKILLS_SOURCE_REL
        src.parent.mkdir(parents=True)
        return repo, home, src, dest

    def test_no_source_and_no_diff(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td, _skills_yaml(50))
            self.assertEqual(
                night_sync.skills_publish(repo, home, AGENT,
                                          "up-to-date")["action"],
                "skip-no-source")
            src.write_bytes(dest.read_bytes())
            self.assertEqual(
                night_sync.skills_publish(repo, home, AGENT,
                                          "up-to-date")["action"], "ok")

    def test_skip_when_pull_not_clean(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td, _skills_yaml(50))
            src.write_text(_skills_yaml(51), encoding="utf-8")
            result = night_sync.skills_publish(repo, home, AGENT, "not-ff")
            self.assertEqual(result["action"], "skip-pull-not-clean")
            self.assertTrue(result["needs_agent"])
            self.assertEqual(dest.read_text(encoding="utf-8"),
                             _skills_yaml(50))

    def test_publish_ingests_and_calls_scoped_publish(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td, _skills_yaml(50))
            src.write_text(_skills_yaml(51, "connected"), encoding="utf-8")
            calls = []
            result = night_sync.skills_publish(
                repo, home, AGENT, "pulled",
                publish_fn=lambda: calls.append(1) or
                {"action": "cycle-done"})
            self.assertEqual(result["action"], "published")
            self.assertFalse(result["needs_agent"])
            self.assertEqual(calls, [1])
            self.assertEqual(dest.read_text(encoding="utf-8"),
                             _skills_yaml(51, "connected"))

    def test_publish_creates_missing_dest(self):
        # repo 側スナップショットが無い agent でも作る
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td)
            src.write_text(_skills_yaml(50), encoding="utf-8")
            result = night_sync.skills_publish(
                repo, home, AGENT, "up-to-date",
                publish_fn=lambda: {"action": "cycle-done"})
            self.assertEqual(result["action"], "published")
            self.assertEqual(dest.read_text(encoding="utf-8"),
                             _skills_yaml(50))

    def test_shrink_guard_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td, _skills_yaml(200))
            src.write_text(_skills_yaml(1), encoding="utf-8")
            result = night_sync.skills_publish(
                repo, home, AGENT, "up-to-date",
                publish_fn=lambda: self.fail("publish must not run"))
            self.assertEqual(result["action"], "blocked")
            self.assertTrue(result["needs_agent"])
            self.assertEqual(dest.read_text(encoding="utf-8"),
                             _skills_yaml(200))

    def test_invalid_yaml_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            repo, home, src, dest = self._setup(td, _skills_yaml(50))
            src.write_text("entries: [broken\n" + "# pad\n" * 300,
                           encoding="utf-8")
            result = night_sync.skills_publish(
                repo, home, AGENT, "up-to-date",
                publish_fn=lambda: self.fail("publish must not run"))
            self.assertEqual(result["action"], "blocked")
            self.assertTrue(result["needs_agent"])
            self.assertEqual(dest.read_text(encoding="utf-8"),
                             _skills_yaml(50))


if __name__ == "__main__":
    unittest.main()
