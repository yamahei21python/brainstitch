"""auto_pull（変更検知で自動 pull）のテスト。一時ディレクトリのみ使用。"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import auto_pull  # noqa: E402

AGENT = "TestAgent"
NOW = 1_800_000_000.0


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], check=True,
                       capture_output=True, text=True)
    return r.stdout.strip()


class AutoPullTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.origin = root / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main",
                        str(self.origin)], check=True)
        self.seed = root / "seed"
        subprocess.run(["git", "clone", "-q", str(self.origin),
                        str(self.seed)], check=True)
        for repo in (self.seed,):
            _git(repo, "config", "user.email", "t@example.invalid")
            _git(repo, "config", "user.name", "t")
        (self.seed / "file.txt").write_text("v1\n", encoding="utf-8")
        _git(self.seed, "add", "-A")
        _git(self.seed, "commit", "-qm", "init")
        _git(self.seed, "push", "-q", "origin", "main")
        self.repo = root / "clone"
        subprocess.run(["git", "clone", "-q", str(self.origin),
                        str(self.repo)], check=True)
        _git(self.repo, "config", "user.email", "t@example.invalid")
        _git(self.repo, "config", "user.name", "t")
        self.home = root / "home"
        self.home.mkdir()
        self.state = root / "state"
        self.rendered = []

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _advance_origin(self, text: str = "v2\n") -> str:
        (self.seed / "file.txt").write_text(text, encoding="utf-8")
        _git(self.seed, "commit", "-qam", "advance")
        _git(self.seed, "push", "-q", "origin", "main")
        return _git(self.seed, "rev-parse", "HEAD")

    def _run(self, now: float = NOW, **kw) -> dict:
        kw.setdefault("remote_url", str(self.origin))
        kw.setdefault("render_fn",
                      lambda repo, agent: self.rendered.append(agent)
                      or {"total_bytes": 1})
        kw.setdefault("core_diff_fn", lambda: [])
        return auto_pull.run_auto_pull(
            self.repo, self.home, AGENT, state_dir=self.state,
            now=now, **kw)

    def test_clean_behind_pulls_and_renders(self) -> None:
        remote_head = self._advance_origin()
        out = self._run()
        self.assertEqual(out["action"], "pulled")
        self.assertEqual(out["pulled_commits"], 1)
        self.assertFalse(out["needs_agent"])
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"),
                         remote_head)
        self.assertEqual((self.repo / "file.txt").read_text(
            encoding="utf-8"), "v2\n")
        self.assertEqual(self.rendered, [AGENT])

    def test_pulled_core_diff_needs_agent(self) -> None:
        self._advance_origin()
        out = self._run(core_diff_fn=lambda: [
            {"key": "agents_md", "action": "would-sync"}])
        self.assertEqual(out["action"], "pulled")
        self.assertEqual(out["core_diffs"], ["agents_md"])
        self.assertTrue(out["needs_agent"])

    def test_dirty_skips_and_keeps_worktree(self) -> None:
        self._advance_origin()
        (self.repo / "file.txt").write_text("local edit\n",
                                            encoding="utf-8")
        before = _git(self.repo, "rev-parse", "HEAD")
        out = self._run()
        self.assertEqual(out["action"], "skip-dirty")
        self.assertTrue(out["needs_agent"])
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual((self.repo / "file.txt").read_text(
            encoding="utf-8"), "local edit\n")
        # 同一 signature の再通知は抑止される
        out2 = self._run(now=NOW + 300)
        self.assertEqual(out2["action"], "skip-dirty")
        self.assertFalse(out2["needs_agent"])
        self.assertTrue(out2["suppressed"])
        # dirty 解消後は fetch スロットル中でも次 poll で pull できる
        _git(self.repo, "checkout", "--", "file.txt")
        out3 = self._run(now=NOW + 600)
        self.assertEqual(out3["action"], "pulled")
        self.assertFalse(out3["fetched"])

    def test_divergence_skips(self) -> None:
        self._advance_origin()
        (self.repo / "local.txt").write_text("local\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "local")
        before = _git(self.repo, "rev-parse", "HEAD")
        out = self._run()
        self.assertEqual(out["action"], "skip-diverged")
        self.assertTrue(out["needs_agent"])
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), before)

    def test_fetch_failure_is_unknown_silent(self) -> None:
        self._advance_origin()
        before = _git(self.repo, "rev-parse", "HEAD")
        out = self._run(remote_url=str(Path(self._tmp.name) / "nope.git"))
        self.assertEqual(out["action"], "unknown")
        self.assertEqual(out["reason"], "fetch-failed")
        self.assertFalse(out["needs_agent"])
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), before)

    def test_up_to_date_and_ahead(self) -> None:
        out = self._run()
        self.assertEqual(out["action"], "up-to-date")
        self.assertFalse(out["needs_agent"])
        (self.repo / "local.txt").write_text("local\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "local")
        out2 = self._run(now=NOW + 300)
        self.assertEqual(out2["action"], "ahead")
        self.assertFalse(out2["needs_agent"])

    def test_untracked_clash_skips_but_plain_untracked_pulls(
            self) -> None:
        (self.seed / "new.txt").write_text("remote\n", encoding="utf-8")
        _git(self.seed, "add", "-A")
        _git(self.seed, "commit", "-qm", "add new")
        _git(self.seed, "push", "-q", "origin", "main")
        (self.repo / "new.txt").write_text("mine\n", encoding="utf-8")
        out = self._run()
        self.assertEqual(out["action"], "skip-dirty")
        self.assertEqual((self.repo / "new.txt").read_text(
            encoding="utf-8"), "mine\n")
        (self.repo / "new.txt").unlink()
        (self.repo / "scratch.txt").write_text("x\n", encoding="utf-8")
        out2 = self._run(now=NOW + 300)
        self.assertEqual(out2["action"], "pulled")
        self.assertTrue((self.repo / "scratch.txt").exists())

    def test_dry_run_would_pull_without_merge(self) -> None:
        self._advance_origin()
        before = _git(self.repo, "rev-parse", "HEAD")
        out = self._run(dry_run=True)
        self.assertEqual(out["action"], "would-pull")
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(self.rendered, [])

    def test_not_main_skips(self) -> None:
        self._advance_origin()
        _git(self.repo, "checkout", "-qb", "feature")
        out = self._run()
        self.assertEqual(out["action"], "skip-not-main")
        self.assertTrue(out["needs_agent"])


if __name__ == "__main__":
    unittest.main()
