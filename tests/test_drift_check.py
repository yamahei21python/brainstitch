"""drift_check（乖離検知）のテスト。一時ディレクトリのみ使用。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import drift_check  # noqa: E402

AGENT = "TestAgent"
NOW = 1_800_000_000.0


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


class DriftCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        # bare origin + clone（origin/main と HEAD が一致した正常状態）
        self.origin = root / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main",
                        str(self.origin)], check=True)
        seed = root / "seed"
        subprocess.run(["git", "clone", "-q", str(self.origin),
                        str(seed)], check=True)
        _git(seed, "config", "user.email", "t@example.invalid")
        _git(seed, "config", "user.name", "t")
        (seed / "build").mkdir()
        (seed / "build" / f"MEMORY.{AGENT}.md").write_text(
            "memory v1\n", encoding="utf-8")
        _git(seed, "add", "-A")
        _git(seed, "commit", "-qm", "init")
        _git(seed, "push", "-q", "origin", "main")
        self.repo = root / "clone"
        subprocess.run(["git", "clone", "-q", str(self.origin),
                        str(self.repo)], check=True)
        _git(self.repo, "config", "user.email", "t@example.invalid")
        _git(self.repo, "config", "user.name", "t")
        # 正常な home: MEMORY 一致 + symlink 3点
        self.home = root / "home"
        (self.home / "memory" / "people").mkdir(parents=True)
        (self.home / "memory" / "groups").mkdir(parents=True)
        (self.home / "workspace").mkdir(parents=True)
        (self.home / "MEMORY.md").write_text("memory v1\n",
                                             encoding="utf-8")
        target = root / "targets"
        (target / "skills").mkdir(parents=True)
        (target / "people.md").write_text("p\n", encoding="utf-8")
        (target / "groups.md").write_text("g\n", encoding="utf-8")
        os.symlink(target / "people.md",
                   self.home / "memory" / "people" / "INDEX.md")
        os.symlink(target / "groups.md",
                   self.home / "memory" / "groups" / "INDEX.md")
        os.symlink(target / "skills",
                   self.home / "workspace" / "custom-skills")
        self.state = root / "state"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_drift(self, **kw) -> dict:
        kw.setdefault("now", NOW)
        kw.setdefault("fetch_interval", 0)
        return drift_check.run_check(self.repo, self.home, AGENT,
                                     self.state, **kw)

    def kinds(self, out: dict) -> list[str]:
        return sorted(d["kind"] for d in out["drift"])

    def test_normal_is_silent(self) -> None:
        out = self.run_drift()
        self.assertEqual(out["drift"], [])
        self.assertEqual(out["unknown"], [])
        self.assertFalse(out["needs_agent"])
        # CLI も exit 0・無音（needs_agent false）
        r = subprocess.run(
            [sys.executable, str(REPO_ROOT / "tools" / "drift_check.py"),
             "--repo", str(self.repo), "--home", str(self.home),
             "--agent", AGENT, "--state", str(self.state),
             "--fetch-interval", "0", "--now", str(NOW)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertFalse(json.loads(r.stdout)["needs_agent"])

    def test_dirty_detected_with_count(self) -> None:
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        (self.repo / "b.txt").write_text("b\n", encoding="utf-8")
        out = self.run_drift()
        self.assertTrue(out["needs_agent"])
        self.assertEqual(self.kinds(out), ["dirty"])
        self.assertEqual(out["drift"][0]["count"], 2)

    def test_symlink_missing_and_not_symlink_and_broken(self) -> None:
        (self.home / "memory" / "people" / "INDEX.md").unlink()
        groups = self.home / "memory" / "groups" / "INDEX.md"
        groups.unlink()
        groups.write_text("real file\n", encoding="utf-8")
        skills = self.home / "workspace" / "custom-skills"
        skills.unlink()
        os.symlink(self.home / "nowhere", skills)
        out = self.run_drift()
        self.assertTrue(out["needs_agent"])
        self.assertEqual(self.kinds(out), ["symlink-broken-target",
                                           "symlink-missing",
                                           "symlink-not-symlink"])

    def test_memory_mismatch_detected(self) -> None:
        (self.home / "MEMORY.md").write_text("memory v2 home only\n",
                                             encoding="utf-8")
        out = self.run_drift()
        self.assertTrue(out["needs_agent"])
        self.assertEqual(self.kinds(out), ["memory-mismatch"])
        self.assertNotEqual(out["drift"][0]["home_sha256"],
                            out["drift"][0]["build_sha256"])

    def test_memory_agent_unknown_is_silent(self) -> None:
        (self.home / "MEMORY.md").write_text("diff\n", encoding="utf-8")
        out = drift_check.run_check(self.repo, self.home, "",
                                    self.state, now=NOW,
                                    fetch_interval=0)
        self.assertEqual(out["drift"], [])
        self.assertIn("memory:agent-unknown", out["unknown"])
        self.assertFalse(out["needs_agent"])

    def test_origin_behind_detected(self) -> None:
        seed = Path(self._tmp.name) / "seed"
        (seed / "new.txt").write_text("n\n", encoding="utf-8")
        _git(seed, "add", "-A")
        _git(seed, "commit", "-qm", "advance")
        _git(seed, "push", "-q", "origin", "main")
        out = self.run_drift()
        self.assertTrue(out["needs_agent"])
        self.assertEqual(self.kinds(out), ["origin-behind"])
        self.assertEqual(out["drift"][0]["behind"], 1)

    def test_origin_unfetchable_uses_existing_ref(self) -> None:
        # private repo では認証なし fetch が失敗するが、auto_pull が
        # 更新した origin/main ref で照合する（fetch失敗=unknown に
        # しない）。up-to-date なら無音、behind なら検知する。
        _git(self.repo, "remote", "set-url", "origin",
             str(Path(self._tmp.name) / "no-such-remote"))
        out = self.run_drift()
        self.assertEqual(out["drift"], [])
        self.assertFalse(out["needs_agent"])
        self.assertTrue(out["checks"]["origin"]["fetch_failed"])
        # auto_pull 相当: ref だけ進んだ状態（behind）も検知する
        seed = Path(self._tmp.name) / "seed"
        (seed / "build" / f"MEMORY.{AGENT}.md").write_text(
            "memory v2\n", encoding="utf-8")
        _git(seed, "commit", "-qam", "advance")
        _git(seed, "push", "-q", "origin", "main")
        _git(self.repo, "fetch", "-q", str(self.origin),
             "+refs/heads/main:refs/remotes/origin/main")
        out2 = self.run_drift(now=NOW + 3600)
        self.assertEqual(self.kinds(out2), ["origin-behind"])

    def test_same_signature_suppressed_then_renotified(self) -> None:
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        first = self.run_drift()
        self.assertTrue(first["needs_agent"])
        second = self.run_drift(now=NOW + 300)
        self.assertFalse(second["needs_agent"])
        self.assertTrue(second["suppressed"])
        self.assertEqual(first["signature"], second["signature"])
        # 件数が増えても signature は同じ（再通知しない）
        (self.repo / "b.txt").write_text("b\n", encoding="utf-8")
        third = self.run_drift(now=NOW + 600)
        self.assertFalse(third["needs_agent"])
        self.assertEqual(third["drift"][0]["count"], 2)
        # 6時間経過で再通知
        later = self.run_drift(now=NOW + 6 * 3600)
        self.assertTrue(later["needs_agent"])
        # 解消→再発は即通知
        (self.repo / "a.txt").unlink()
        (self.repo / "b.txt").unlink()
        clean = self.run_drift(now=NOW + 6 * 3600 + 300)
        self.assertFalse(clean["needs_agent"])
        (self.repo / "c.txt").write_text("c\n", encoding="utf-8")
        again = self.run_drift(now=NOW + 6 * 3600 + 600)
        self.assertTrue(again["needs_agent"])


if __name__ == "__main__":
    unittest.main()
