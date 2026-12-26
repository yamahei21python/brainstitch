"""publish gate の PR 差分全体判定と sync_daemon held flush のテスト。"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import client_measure  # noqa: E402
import repo_sync  # noqa: E402
import sync_daemon  # noqa: E402


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def make_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "README.md").write_text("base\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    return root


def commit_file(repo: Path, rel: str, text: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(repo, "add", rel)
    git(repo, "commit", "-qm", f"update {rel}")
    return git(repo, "rev-parse", "HEAD")


class PublishGateDiffTest(unittest.TestCase):
    def test_ahead_protected_path_blocks_sync_gate(self):
        """ahead の申告外保護パス commit が gate に入る（巻き込み防止）。"""
        with tempfile.TemporaryDirectory() as td:
            repo = make_repo(Path(td) / "repo")
            git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            # ローカル ahead: 保護パス commit（publish 申告には含めない）
            commit_file(repo, "tools/evil.py", "# ahead\n")
            rel = "agents/example-agent/alignment/SYNTHESIS.md"
            head = commit_file(repo, rel, "synthesis\n")
            app = SimpleNamespace(dry_run=True, repo_slug="o/r")
            plan = repo_sync.publish(
                repo,
                [{"sha": head, "subject": "alignment", "writer": "w",
                  "agent": "example-agent", "paths": [rel]}],
                "sync", "example-agent", app, dry_run=True)
            self.assertTrue(plan["gate_diff_known"])
            self.assertIn("tools/evil.py", plan["gate_paths"])
            self.assertIn("tools/evil.py",
                          plan["gate"]["protected_paths"])
            self.assertFalse(plan["gate"]["mergeable"])

    def test_clean_diff_is_mergeable(self):
        with tempfile.TemporaryDirectory() as td:
            repo = make_repo(Path(td) / "repo")
            git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            rel = "agents/example-agent/alignment/SYNTHESIS.md"
            head = commit_file(repo, rel, "synthesis\n")
            app = SimpleNamespace(dry_run=True, repo_slug="o/r")
            plan = repo_sync.publish(
                repo,
                [{"sha": head, "subject": "alignment", "writer": "w",
                  "agent": "example-agent", "paths": [rel]}],
                "sync", "example-agent", app, dry_run=True)
            self.assertTrue(plan["gate"]["mergeable"], plan["gate"])

    def test_merge_review_pr_reads_all_file_pages(self):
        """PR files 2ページ目の保護パスも gate が見る。"""
        pages = {
            1: [{"filename": f"agents/a/f{i}.md"} for i in range(100)],
            2: [{"filename": "tools/evil.py"}],
        }

        class FakeApp:
            dry_run = False
            repo_slug = "o/r"

            def __init__(self):
                self.merged = []

            def api(self, method, path, body=None):
                if "/pulls/7/files" in path:
                    page = int(path.rsplit("page=", 1)[1])
                    return pages.get(page, [])
                if "/pulls/7/reviews" in path:
                    return []
                if "check-runs" in path:
                    return {"check_runs": [
                        {"name": "validate", "conclusion": "success"}]}
                if path.endswith("/pulls/7"):
                    return {"head": {"sha": "abc"}}
                return {}

            def merge_pr(self, number, msg):
                self.merged.append(number)

        app = FakeApp()
        with tempfile.TemporaryDirectory() as td:
            result = repo_sync.merge_review_pr(Path(td), app, 7, "msg")
        self.assertFalse(result["merged"])
        self.assertEqual(app.merged, [])
        self.assertIn("tools/evil.py",
                      result["gate"]["protected_paths"])


class HeldFlushTest(unittest.TestCase):
    def _setup(self, td: str):
        repo = make_repo(Path(td) / "repo")
        state_dir = Path(td) / "state"
        state_dir.mkdir()
        held = {"sha": "heldsha", "subject": "held", "writer": "w",
                "agent": "example-agent", "paths": ["agents/a/x.md"],
                "lane": "sync"}
        sync_daemon.save_debounce_state(state_dir, {
            "window_started_at": 1000.0, "pending": [held],
            "last_publish_at": None})
        return repo, state_dir, held

    def _run(self, repo, state_dir, classify_result, **kwargs):
        published = []

        def fake_publish(repo_, commits, lane, agent, app, dry_run=False):
            published.append((lane, [c["sha"] for c in commits]))
            return {"branch": "sync/x", "lane": lane}

        with mock.patch.object(sync_daemon, "classify",
                               return_value=classify_result), \
                mock.patch.object(
                    sync_daemon, "validate_repo",
                    return_value=SimpleNamespace(errors=[])), \
                mock.patch.object(sync_daemon, "publish", fake_publish), \
                mock.patch.object(
                    sync_daemon, "GitHubApp",
                    return_value=SimpleNamespace(dry_run=False)):
            kwargs.setdefault("debounce_minutes", 15)
            result = sync_daemon.run_cycle(
                repo, "example-agent", state_dir=state_dir,
                backup_root=state_dir / "backups", **kwargs)
        return result, published

    def test_scoped_publish_does_not_flush_held(self):
        with tempfile.TemporaryDirectory() as td:
            repo, state_dir, held = self._setup(td)
            rel = "agents/example-agent/alignment/SYNTHESIS.md"
            path = repo / rel
            path.parent.mkdir(parents=True)
            path.write_text("synthesis\n", encoding="utf-8")
            result, published = self._run(
                repo, state_dir,
                {"by_writer": {"w": [rel]}, "human": [],
                 "unattributed": []},
                now=True, only_paths=[rel], now_epoch=1001.0)
            self.assertEqual(len(published), 1)
            self.assertNotIn(held["sha"], published[0][1])
            self.assertEqual(result["debounce"]["held"], [held["sha"]])
            state = sync_daemon.load_debounce_state(state_dir)
            self.assertEqual([c["sha"] for c in state["pending"]],
                             [held["sha"]])

    def test_flush_pending_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            repo, state_dir, held = self._setup(td)
            _result, published = self._run(
                repo, state_dir,
                {"by_writer": {}, "human": [], "unattributed": []},
                flush_pending=True, now_epoch=1001.0)
            self.assertEqual(published, [("sync", [held["sha"]])])
            state = sync_daemon.load_debounce_state(state_dir)
            self.assertEqual(state["pending"], [])

    def test_watch_cycle_flushes_on_window_expiry(self):
        with tempfile.TemporaryDirectory() as td:
            repo, state_dir, held = self._setup(td)
            empty = {"by_writer": {}, "human": [], "unattributed": []}
            # 窓内（新規 commit 無し）では流れない
            _r, published = self._run(repo, state_dir, empty,
                                      now_epoch=1001.0,
                                      debounce_minutes=15)
            self.assertEqual(published, [])
            # 窓満了後のサイクル（定期トリガー）で流れる
            _r, published = self._run(repo, state_dir, empty,
                                      now_epoch=1000.0 + 15 * 60,
                                      debounce_minutes=15)
            self.assertEqual(published, [("sync", [held["sha"]])])


class PublishTokenHygieneTest(unittest.TestCase):
    def test_publish_auth_not_in_argv_or_url(self):
        calls = []
        token = "ghs_secretTokenValue123"

        class FakeApp:
            dry_run = False
            repo_slug = "owner/repo"

            def token(self):
                return token

            def create_check_run(self, sha):
                return {}

            def create_pr(self, branch, title, body, labels=None):
                return {"number": 5, "html_url": "https://x/pull/5"}

            def api(self, method, path, body=None):
                if "/git/ref/heads/" in path:
                    return {"object": {"sha": "a" * 40}}
                if path.endswith("/pulls/5"):
                    return {"merged": True, "merge_commit_sha": "b" * 40,
                            "html_url": "https://x/pull/5"}
                if "/pulls/5/files" in path:
                    return [{"filename": "a.md"}]
                return []

            def merge_pr(self, number, msg):
                return True

        def fake_git(repo, *args, check=True, env=None):
            calls.append((args, env))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as td:
            head = "a" * 40
            with mock.patch.object(repo_sync, "pr_diff_paths",
                                   return_value=[]), \
                    mock.patch.object(
                        repo_sync, "_gate_for_paths",
                        return_value={"mergeable": True, "reasons": [],
                                      "protected_paths": []}), \
                    mock.patch.object(repo_sync, "_git", fake_git):
                repo_sync.publish(
                    Path(td),
                    [{"sha": head, "subject": "s", "writer": "w",
                      "agent": "example-agent", "paths": ["a.md"]}],
                    "sync", "example-agent", FakeApp())
        # fetch + push の2回。URL・argv に token を載せず env で渡す
        self.assertEqual(len(calls), 2)
        for args, env in calls:
            joined = " ".join(args)
            self.assertNotIn(token, joined)
            self.assertNotIn("x-access-token", joined)
            self.assertIn("https://github.com/owner/repo.git", args)
            self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.extraHeader")
            self.assertIn("AUTHORIZATION: basic ",
                          env["GIT_CONFIG_VALUE_0"])
            # env の認証情報が app.token() の戻り値であること
            # （メソッド自体を渡す回帰の検出）
            import base64
            basic = env["GIT_CONFIG_VALUE_0"].split("basic ", 1)[1]
            self.assertEqual(
                base64.b64decode(basic).decode(),
                f"x-access-token:{token}")


class ValidateBeforeCommitTest(unittest.TestCase):
    def _repo_with_two_writers(self, td: str):
        repo = make_repo(Path(td) / "repo")
        for rel in ("tools/a.py", "tools/b.py"):
            path = repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"# {rel}\n", encoding="utf-8")
        state_dir = Path(td) / "state"
        state_dir.mkdir()
        classify = {"by_writer": {"w1": ["tools/a.py"],
                                  "w2": ["tools/b.py"]},
                    "human": [], "unattributed": []}
        return repo, state_dir, classify

    def test_validate_failure_leaves_no_partial_commits(self):
        with tempfile.TemporaryDirectory() as td:
            repo, state_dir, classify = self._repo_with_two_writers(td)
            head_before = git(repo, "rev-parse", "HEAD")
            published = []
            with mock.patch.object(sync_daemon, "classify",
                                   return_value=classify), \
                    mock.patch.object(
                        sync_daemon, "validate_repo",
                        return_value=SimpleNamespace(errors=["boom"])) as v, \
                    mock.patch.object(
                        sync_daemon, "GitHubApp",
                        return_value=SimpleNamespace(dry_run=False)), \
                    mock.patch.object(
                        sync_daemon, "publish",
                        lambda *a, **kw: published.append(a)):
                result = sync_daemon.run_cycle(
                    repo, "example-agent", state_dir=state_dir,
                    backup_root=state_dir / "backups", debounce_minutes=15)
            self.assertEqual(result["action"], "validate-failed")
            self.assertEqual(result["errors"], ["boom"])
            self.assertEqual(result["commits"], [])
            # 全 writer 分を commit する前に1回だけ validate する
            self.assertEqual(v.call_count, 1)
            self.assertEqual(git(repo, "rev-parse", "HEAD"), head_before)
            self.assertEqual(published, [])
            status = git(repo, "status", "--porcelain",
                         "--untracked-files=all")
            self.assertIn("tools/a.py", status)
            self.assertIn("tools/b.py", status)

    def test_validate_once_then_commit_all_writers(self):
        with tempfile.TemporaryDirectory() as td:
            repo, state_dir, classify = self._repo_with_two_writers(td)
            published = []
            with mock.patch.object(sync_daemon, "classify",
                                   return_value=classify), \
                    mock.patch.object(
                        sync_daemon, "validate_repo",
                        return_value=SimpleNamespace(errors=[])) as v, \
                    mock.patch.object(
                        sync_daemon, "GitHubApp",
                        return_value=SimpleNamespace(dry_run=False)), \
                    mock.patch.object(
                        sync_daemon, "publish",
                        lambda *a, **kw: published.append(a) or
                        {"branch": "sync/x"}):
                result = sync_daemon.run_cycle(
                    repo, "example-agent", state_dir=state_dir,
                    backup_root=state_dir / "backups", debounce_minutes=15,
                    now=True)
            self.assertEqual(result["action"], "cycle-done")
            self.assertEqual(len(result["commits"]), 2)
            self.assertEqual(v.call_count, 1)
            # tools/** は保護パスなので review レーンで1件ずつ publish（2件）
            self.assertEqual(len(published), 2)
            subjects = [c["subject"] for c in result["commits"]]
            self.assertEqual(sorted(subjects),
                             ["w1: update 1 file(s)", "w2: update 1 file(s)"])


class DriftDisabledCoreTest(unittest.TestCase):
    def test_disabled_core_is_not_drift(self):
        desired = {
            "scripts": [], "hooks": [],
            "core_files": [
                {"key": "MEMORY.md", "sha256": "a" * 64,
                 "method": "copy", "enabled": False},
                {"key": "AGENTS.md", "sha256": "b" * 64,
                 "method": "copy", "enabled": True},
            ],
        }
        measured = {
            "scripts": [], "hooks": [],
            "core_files": [
                {"key": "MEMORY.md", "exists": True,
                 "sha256": "c" * 64, "location": "home",
                 "is_symlink": False},
                {"key": "AGENTS.md", "exists": True,
                 "sha256": "d" * 64, "location": "home",
                 "is_symlink": False},
            ],
        }
        drifts = client_measure.detect_drift(desired, measured)
        self.assertEqual([(d["kind"], d["target"]) for d in drifts],
                         [("core_file", "AGENTS.md")])


if __name__ == "__main__":
    unittest.main()
