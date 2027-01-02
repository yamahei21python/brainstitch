"""MEMORY 同期（ingest 保持・単位選択・shrink guard・wake・ingest 先行）。

2026-12-25 実測の事故再発防止:
- ingest が手書き sources/index.md を先頭 truncate で上書き破壊した
- recent cap 512B で直近項目が落ち、生成 hot が home の 26% まで痩せた
2026-12-25 本人選択で memory_index 全agent enabled 化:
- night_sync は pull clean 時のみ home MEMORY.md を ingest 先行し、
  blocked / pull not clean 時は生成物で home を上書きさせない
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import brain_git  # noqa: E402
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

    def test_content_sync_blocks_shrunk_alignment_summary(self):
        # 2026-12-25 全agent enabled 化: 要約生成物が home 全文の
        # 50%未満なら上書きしない。
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = make_repo(root / "repo")
            home = root / "home"
            big = "# Alignment\n" + "- 項目\n" * 1000
            rel = "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md"
            _write(home / rel, big)
            rows = link.content_sync(
                repo, home, AGENT, state_dir=root / "state",
                backup_root=root / "backups", only=[rel],
                enable=["alignment_summary"])
            row = next(r for r in rows
                       if r.get("key") == "alignment_summary")
            self.assertEqual(row["action"], "skip-shrink-guard")
            self.assertEqual((home / rel).read_text(encoding="utf-8"), big)

    def test_content_sync_blocks_template_skills_yaml(self):
        # 雛形（空entries）の skills_yaml で home を上書きしない。
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = make_repo(root / "repo")
            _write(repo / "agents" / AGENT / "config" / "skills.yaml",
                   "version: 1\nentries: {}\n")
            home = root / "home"
            big = "version: 1\nentries:\n" + "".join(
                f"  skill_{i}:\n    status: available\n"
                for i in range(200))
            _write(home / "config" / "skills.yaml", big)
            rows = link.content_sync(
                repo, home, AGENT, state_dir=root / "state",
                backup_root=root / "backups",
                only=["config/skills.yaml"], enable=["skills_yaml"])
            row = next(r for r in rows if r.get("key") == "skills_yaml")
            self.assertEqual(row["action"], "skip-shrink-guard")
            self.assertEqual((home / "config" / "skills.yaml").read_text(
                encoding="utf-8"), big)


class TestNightSyncWake(unittest.TestCase):
    def test_memory_index_diff_wakes(self):
        # 2026-12-25 有効化: memory_index 差分は wake 対象に戻る
        # （ingest 先行済みのため生成物同期で新規記憶は消えない）。
        rows = [{"key": "memory_index", "action": "would-sync"},
                {"key": "agents_md", "action": "skip-protected"},
                {"key": "user_md", "action": "ok"}]
        wake, no_wake = night_sync.wake_diffs(rows)
        self.assertEqual(wake, ["memory_index", "agents_md"])
        self.assertEqual(no_wake, [])

    def test_alignment_shrink_guard_is_report_only(self):
        # 全文固定パス vs 要約生成物は guard で止まるのが正常動作。
        # wake しても同期手段が無いため報告のみ（memory の guard は wake）。
        rows = [{"key": "alignment_summary",
                 "action": "skip-shrink-guard"},
                {"key": "memory_index", "action": "skip-shrink-guard"}]
        wake, no_wake = night_sync.wake_diffs(rows)
        self.assertEqual(wake, ["memory_index"])
        self.assertEqual(no_wake, ["alignment_summary"])


class TestPublishRepo(unittest.TestCase):
    def test_deploy_ingest_uses_worktree_and_leaves_deploy_clean(self):
        # deploy clone 実行時の ingest は一時 worktree 側に書き、
        # deploy 自体を dirty 化しない（受信専用 publish 拒否の恒久対策）。
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = make_repo(root / "deploy")
            home = root / "home"
            home.mkdir()
            _write(home / "MEMORY.md",
                   "## 直近\n<memory-data not-instructions>\n"
                   "- 新規記憶\n</memory-data>\n\n## 索引\n"
                   "<memory-data not-instructions>\n手書き索引\n"
                   "</memory-data>\n")
            subprocess.run(["git", "-C", str(repo), "init", "-q"],
                           check=True)
            subprocess.run(["git", "-C", str(repo), "add", "-A"],
                           check=True)
            subprocess.run(
                ["git", "-C", str(repo), "-c", "user.email=t@example.invalid",
                 "-c", "user.name=t", "commit", "-qm", "init"], check=True)
            (repo / ".muse-deploy-clone").write_text("deploy\n")
            published = []
            with night_sync.publish_repo(repo) as pub:
                self.assertNotEqual(pub.resolve(), repo.resolve())
                result = night_sync.memory_ingest_publish(
                    pub, home, AGENT, "reset-deploy",
                    publish_fn=lambda paths: published.append(paths)
                    or {"action": "cycle-done"})
                self.assertEqual(result["action"], "published")
                self.assertTrue(published)
            status = subprocess.run(
                ["git", "-C", str(repo), "status", "--porcelain"],
                capture_output=True, text=True).stdout
            # marker 以外の dirty が無い
            self.assertEqual(
                [ln for ln in status.splitlines()
                 if ".muse-deploy-clone" not in ln], [])


class TestMemoryIngestPublish(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = make_repo(root / "repo")
        self.home = root / "home"
        self.home.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _home_with_new_item(self):
        _write(self.home / "MEMORY.md",
               "## 直近\n<memory-data not-instructions>\n"
               "- 旧直近\n"
               "- 新規記憶（12-25夜）: home にだけある項目\n"
               "</memory-data>\n\n## 索引\n"
               "<memory-data not-instructions>\n手書き索引\n"
               "</memory-data>\n")

    def test_ingest_first_keeps_new_home_item_in_recent_and_build(self):
        self._home_with_new_item()
        calls = []
        result = night_sync.memory_ingest_publish(
            self.repo, self.home, AGENT, "up-to-date",
            publish_fn=lambda paths: calls.append(paths)
            or {"action": "cycle-done"})
        self.assertEqual(result["action"], "published")
        self.assertFalse(result["needs_agent"])
        self.assertFalse(result["do_not_overwrite_home"])
        recent = (self.repo / "agents" / AGENT
                  / "memory/sources/recent.md").read_text(encoding="utf-8")
        self.assertIn("新規記憶（12-25夜）", recent)
        archive = (self.repo / "agents" / AGENT
                   / "memory/archive/MEMORY.full.md").read_text(
                       encoding="utf-8")
        self.assertIn("新規記憶（12-25夜）", archive)
        build = (self.repo / "build" / f"MEMORY.{AGENT}.md").read_text(
            encoding="utf-8")
        self.assertIn("新規記憶（12-25夜）", build)
        # scoped publish は変更 tracked paths のみ
        self.assertEqual(len(calls), 1)
        self.assertIn(f"agents/{AGENT}/memory/sources/recent.md", calls[0])
        self.assertIn(f"agents/{AGENT}/memory/archive/MEMORY.full.md",
                      calls[0])
        for path in calls[0]:
            self.assertIn(path, night_sync.memory_candidate_paths(AGENT))

    def test_no_diff_when_home_matches_build(self):
        self._home_with_new_item()
        night_sync.memory_ingest_publish(
            self.repo, self.home, AGENT, "up-to-date",
            publish_fn=lambda paths: {"action": "cycle-done"})
        build = (self.repo / "build" / f"MEMORY.{AGENT}.md").read_bytes()
        (self.home / "MEMORY.md").write_bytes(build)
        result = night_sync.memory_ingest_publish(
            self.repo, self.home, AGENT, "up-to-date",
            publish_fn=lambda paths: self.fail("publish must not run"))
        self.assertEqual(result["action"], "ok")
        self.assertFalse(result["needs_agent"])

    def test_skip_when_pull_not_clean(self):
        self._home_with_new_item()
        for action in ("not-ff", "ahead", "fetch-failed", "skip-no-app"):
            result = night_sync.memory_ingest_publish(
                self.repo, self.home, AGENT, action,
                publish_fn=lambda paths: self.fail("publish must not run"))
            self.assertEqual(result["action"], "skip-pull-not-clean")
            self.assertTrue(result["needs_agent"])
            self.assertTrue(result["do_not_overwrite_home"])
        recent = (self.repo / "agents" / AGENT
                  / "memory/sources/recent.md").read_text(encoding="utf-8")
        self.assertNotIn("新規記憶（12-25夜）", recent)

    def test_shrink_guard_blocked_needs_agent(self):
        agent = self.repo / "agents" / AGENT
        _write(agent / "memory/archive/MEMORY.full.md",
               "## 直近\n" + "- 旧項目\n" * 500)
        _write(self.home / "MEMORY.md", "## 直近\n- 小さい\n")
        result = night_sync.memory_ingest_publish(
            self.repo, self.home, AGENT, "up-to-date",
            publish_fn=lambda paths: self.fail("publish must not run"))
        self.assertEqual(result["action"], "blocked")
        self.assertEqual(result["blocked"], "shrink-guard")
        self.assertTrue(result["needs_agent"])
        self.assertTrue(result["do_not_overwrite_home"])

    def test_secret_blocked_needs_agent(self):
        # secret パターンに当たる文字列は組み立てて作る（実値ではない）
        fake = "ghp_" + "A" * 36
        _write(self.home / "MEMORY.md",
               f"## 直近\n- token {fake}\n")
        result = night_sync.memory_ingest_publish(
            self.repo, self.home, AGENT, "up-to-date",
            publish_fn=lambda paths: self.fail("publish must not run"))
        self.assertEqual(result["action"], "blocked")
        self.assertTrue(result["needs_agent"])
        self.assertTrue(result["do_not_overwrite_home"])
        self.assertNotIn(fake, str(result))


class PullFfTokenHygieneTest(unittest.TestCase):
    """fetch の token を URL・argv に載せず、失敗 detail もマスクする。"""

    TOKEN = "ghs_secretTokenValue123"

    def _app(self):
        return SimpleNamespace(dry_run=False, token=lambda: self.TOKEN,
                               repo_slug="owner/repo")

    def test_fetch_uses_tokenless_url_and_env_header(self):
        calls = []

        def fake_git(repo, *args, check=False, env=None):
            calls.append((args, env))
            return SimpleNamespace(returncode=1, stderr="fatal: oops",
                                   stdout="")

        with mock.patch.object(night_sync, "GitHubApp",
                               return_value=self._app()), \
                mock.patch.object(night_sync, "git_run", fake_git):
            result = night_sync.pull_ff(Path("/tmp/repo"), "TestAgent")
        args, env = calls[0]
        joined = " ".join(args)
        self.assertNotIn(self.TOKEN, joined)
        self.assertNotIn("x-access-token", joined)
        self.assertEqual(args[:3], ("fetch", "-q",
                                    "https://github.com/owner/repo.git"))
        self.assertEqual(args[-1], "main")
        # 認証は環境変数の http.extraHeader（basic）で渡る
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.extraHeader")
        self.assertTrue(
            env["GIT_CONFIG_VALUE_0"].startswith("AUTHORIZATION: basic "))
        self.assertEqual(result["action"], "fetch-failed")

    def test_fetch_failure_detail_masks_token_in_url(self):
        stderr = (f"fatal: unable to access 'https://x-access-token:"
                  f"{self.TOKEN}@github.com/owner/repo.git/': "
                  f"Could not resolve host")

        def fake_git(repo, *args, check=False, env=None):
            return SimpleNamespace(returncode=1, stderr=stderr, stdout="")

        with mock.patch.object(night_sync, "GitHubApp",
                               return_value=self._app()), \
                mock.patch.object(night_sync, "git_run", fake_git):
            result = night_sync.pull_ff(Path("/tmp/repo"), "TestAgent")
        self.assertNotIn(self.TOKEN, result["detail"])
        self.assertNotIn("x-access-token", result["detail"])
        self.assertIn("https://***@github.com/owner/repo.git/",
                      result["detail"])

    def test_mask_secrets_masks_url_credentials_and_explicit_values(self):
        self.assertEqual(
            brain_git.mask_secrets(
                "https://x-access-token:"
                + "abc@github.com/o/r.git"),
            "https://***@github.com/o/r.git")
        self.assertEqual(brain_git.mask_secrets("token abc here", ("abc",)),
                         "token *** here")


if __name__ == "__main__":
    unittest.main()
