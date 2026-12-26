"""変更制御層（publish fail-closed / deploy clone / hash ACK / brainctl）のテスト。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import brainctl  # noqa: E402
import change_policy  # noqa: E402
import change_status  # noqa: E402
import publish_guard  # noqa: E402
import repo_paths  # noqa: E402
import repo_sync  # noqa: E402
import sync_daemon  # noqa: E402
from brain_common import load_yaml  # noqa: E402
from test_client import make_deploy_repo  # noqa: E402


def _git(repo: Path, *args) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


def _init_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@example.com")
    _git(path, "config", "user.name", "t")
    return path


class IsolatedEnvTestCase(unittest.TestCase):
    """実環境の agent.env / 認証 env を読まないよう os.environ を隔離する。"""

    def setUp(self):
        super().setUp()
        self._env_snapshot = dict(os.environ)
        self._tmp_env = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_env.cleanup)
        for key in list(os.environ):
            if key.startswith("MUSE_BRAIN_"):
                os.environ.pop(key, None)
        os.environ["MUSE_BRAIN_ENV_FILE"] = str(
            Path(self._tmp_env.name) / "isolated-missing.env")
        os.environ["MUSE_BRAIN_KEY_FILE"] = str(
            Path(self._tmp_env.name) / "missing.pem")
        # 実 ~/.config/brainstitch/admin.token を読まない
        os.environ["MUSE_BRAIN_ADMIN_TOKEN_FILE"] = str(
            Path(self._tmp_env.name) / "missing-admin.token")
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        os.environ.clear()
        os.environ.update(self._env_snapshot)


class FakeApp:
    dry_run = False
    repo_slug = "o/r"

    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def api(self, method, path, body=None):
        self.calls.append((method, path))
        key = (method, path)
        if key in self.responses:
            value = self.responses[key]
            if isinstance(value, Exception):
                raise value
            return value
        return None


class PublishGuardTest(IsolatedEnvTestCase):
    def test_stage_ordering_and_complete(self):
        self.assertEqual(publish_guard.stage_of({}), "LOCAL_COMMIT_READY")
        self.assertEqual(publish_guard.stage_of({"pushed": True}), "PUSHED")
        self.assertEqual(
            publish_guard.stage_of({"pushed": True, "pr_created": True}),
            "PR_CREATED")
        self.assertEqual(
            publish_guard.stage_of({"pushed": True, "pr_created": True,
                                    "merged": True}), "MERGED")
        # 完了は MERGED 到達（DESIRED_GENERATED は廃止）
        self.assertTrue(publish_guard.is_complete("MERGED"))
        self.assertFalse(publish_guard.is_complete("PR_CREATED"))
        self.assertNotIn("DESIRED_GENERATED", publish_guard.STAGES)
        self.assertEqual(
            publish_guard.stage_of({"pushed": True, "pr_created": True,
                                    "merged": True,
                                    "desired_generated": True}), "MERGED")

    def test_verify_pr_requires_number_and_url(self):
        with self.assertRaises(publish_guard.PublishError) as ctx:
            publish_guard.verify_pr(FakeApp(), None)
        self.assertEqual(ctx.exception.code, "PR_MISSING")
        with self.assertRaises(publish_guard.PublishError):
            publish_guard.verify_pr(FakeApp(), {"number": 1})
        info = publish_guard.verify_pr(
            FakeApp(), {"number": 3, "html_url": "https://x/pr/3"})
        self.assertEqual(info["number"], 3)

    def test_verify_remote_branch_mismatch(self):
        app = FakeApp({("GET", "/repos/o/r/git/ref/heads/sync/a/x"):
                       {"object": {"sha": "bbb"}}})
        with self.assertRaises(publish_guard.PublishError) as ctx:
            publish_guard.verify_remote_branch(app, "sync/a/x", "aaa")
        self.assertEqual(ctx.exception.code, "REMOTE_SHA_MISMATCH")

    def test_verify_merged_requires_merged_true_and_sha(self):
        app = FakeApp({("GET", "/repos/o/r/pulls/5"): {"merged": False}})
        with self.assertRaises(publish_guard.PublishError):
            publish_guard.verify_merged(app, 5)
        app = FakeApp({("GET", "/repos/o/r/pulls/5"):
                       {"merged": True, "merge_commit_sha": "abc"}})
        self.assertEqual(publish_guard.verify_merged(app, 5)["merge_commit_sha"],
                         "abc")

    def test_require_real_app_rejects_implicit_dry_run(self):
        class Dry:
            dry_run = True
        with self.assertRaises(publish_guard.PublishError) as ctx:
            publish_guard.require_real_app(Dry())
        self.assertEqual(ctx.exception.code, "APP_DRYRUN")

    def test_env_autoload_does_not_override_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "agent.env"
            env_file.write_text(
                "MUSE_BRAIN_AGENT=FromFile\nMUSE_BRAIN_REPO=/tmp/r\n"
                "MUSE_BRAIN_TOKEN=secret-token\n", encoding="utf-8")
            saved = {k: os.environ.get(k) for k in
                     ("MUSE_BRAIN_AGENT", "MUSE_BRAIN_REPO", "MUSE_BRAIN_TOKEN")}
            try:
                os.environ["MUSE_BRAIN_AGENT"] = "FromEnv"
                os.environ.pop("MUSE_BRAIN_REPO", None)
                os.environ.pop("MUSE_BRAIN_TOKEN", None)
                result = publish_guard.load_agent_env_into_environ(env_file)
                self.assertEqual(os.environ["MUSE_BRAIN_AGENT"], "FromEnv")
                self.assertEqual(os.environ["MUSE_BRAIN_REPO"], "/tmp/r")
                self.assertIn("MUSE_BRAIN_TOKEN", result["loaded"])
                self.assertNotIn("secret-token", json.dumps(result))
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_key_file_from_agent_env_is_used(self):
        from github_app import key_path
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "custom-app.pem"
            key.write_text("dummy-key\n", encoding="utf-8")
            env_file = Path(tmp) / "agent.env"
            env_file.write_text(
                f"MUSE_BRAIN_KEY_FILE={key}\n"
                "MUSE_BRAIN_APP_ID=123\n"
                "MUSE_BRAIN_INSTALLATION_ID=456\n"
                "MUSE_BRAIN_REPO_SLUG=o/r\n"
                "MUSE_BRAIN_AUTHORING_REPO=/tmp/authoring\n"
                "MUSE_BRAIN_ADMIN_TOKEN=admin-secret\n"
                "MUSE_BRAIN_ADMIN_TOKEN_FILE=/tmp/admin.token\n",
                encoding="utf-8")
            os.environ.pop("MUSE_BRAIN_KEY_FILE", None)
            os.environ.pop("MUSE_BRAIN_ADMIN_TOKEN_FILE", None)
            result = publish_guard.load_agent_env_into_environ(env_file)
            self.assertIn("MUSE_BRAIN_KEY_FILE", result["loaded"])
            self.assertIn("MUSE_BRAIN_AUTHORING_REPO", result["loaded"])
            self.assertIn("MUSE_BRAIN_ADMIN_TOKEN", result["loaded"])
            self.assertIn("MUSE_BRAIN_ADMIN_TOKEN_FILE", result["loaded"])
            # KEY_FILE が実際に鍵探索へ効くこと
            self.assertEqual(key_path("AnyAgent"), key)
            self.assertEqual(publish_guard.auth_missing_reasons("AnyAgent"), [])
            self.assertNotIn("admin-secret", json.dumps(result))

    def test_env_isolation_active(self):
        self.assertTrue(os.environ["MUSE_BRAIN_ENV_FILE"].startswith(
            self._tmp_env.name))
        self.assertTrue(os.environ["MUSE_BRAIN_KEY_FILE"].startswith(
            self._tmp_env.name))
        self.assertEqual(publish_guard.default_env_file(),
                         Path(os.environ["MUSE_BRAIN_ENV_FILE"]))
        for key in publish_guard.AUTO_ENV_KEYS:
            if key in ("MUSE_BRAIN_ENV_FILE", "MUSE_BRAIN_KEY_FILE",
                       "MUSE_BRAIN_ADMIN_TOKEN_FILE"):
                continue
            self.assertNotIn(key, os.environ)

    def test_admin_token_not_passed_to_git_children(self):
        import brain_git
        os.environ["MUSE_BRAIN_ADMIN_TOKEN"] = "admin-secret"
        os.environ["MUSE_BRAIN_TOKEN"] = "agent-secret"
        for key in ("MUSE_BRAIN_ADMIN_TOKEN", "MUSE_BRAIN_TOKEN"):
            self.assertNotIn(key, brain_git.git_auth_env("app-token"))
            self.assertNotIn(key, brain_git.child_git_env())
        self.assertIn("GIT_CONFIG_COUNT", brain_git.git_auth_env("app-token"))

    def test_auto_env_keys_include_key_file_and_admin(self):
        for key in ("MUSE_BRAIN_KEY_FILE", "MUSE_BRAIN_AUTHORING_REPO",
                    "MUSE_BRAIN_ADMIN_TOKEN", "MUSE_BRAIN_ADMIN_TOKEN_FILE"):
            self.assertIn(key, publish_guard.AUTO_ENV_KEYS)

    def test_require_publish_auth_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "missing.env"
            saved = {k: os.environ.get(k) for k in publish_guard.AUTO_ENV_KEYS}
            try:
                for k in publish_guard.AUTO_ENV_KEYS:
                    os.environ.pop(k, None)
                with self.assertRaises(publish_guard.PublishError) as ctx:
                    publish_guard.require_publish_auth(
                        "TestAgent", env_file=env_file)
                self.assertEqual(ctx.exception.code, "AUTH_MISSING")
                self.assertIn("MUSE_BRAIN_APP_ID", str(ctx.exception))
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


class RepoSyncFailClosedTest(IsolatedEnvTestCase):
    def _dummy_commits(self):
        return [{"sha": "a" * 40, "subject": "s", "writer": "agent",
                 "agent": "A", "paths": ["USER.md"]}]

    def test_publish_refuses_implicit_dry_run(self):
        class DryApp:
            dry_run = True
            repo_slug = "o/r"
            actions = []
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "USER.md").write_text("x\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "init")
            with self.assertRaises(publish_guard.PublishError) as ctx:
                repo_sync.publish(repo, self._dummy_commits(), "sync", "A",
                                  DryApp(), dry_run=False)
            self.assertEqual(ctx.exception.code, "APP_DRYRUN")
            # 明示 dry-run は計画のみで例外にしない
            plan = repo_sync.publish(repo, self._dummy_commits(), "sync", "A",
                                     DryApp(), dry_run=True)
            self.assertTrue(plan["dry_run"])
            self.assertEqual(plan["stage"], "LOCAL_COMMIT_READY")

    def test_squash_message_aggregates_trailers(self):
        commits = [
            {"sha": "a", "subject": "x", "writer": "agent", "agent": "A",
             "trailers": {"Muse-Scope": "all_agents",
                          "Muse-Source": "explicit_user"}},
            {"sha": "b", "subject": "y", "writer": "agent", "agent": "A",
             "trailers": {"Muse-Scope": "all_agents"}},
        ]
        msg = repo_sync.squash_message(commits)
        self.assertIn("Muse-Scope: all_agents", msg)
        self.assertIn("Muse-Source: explicit_user", msg)
        self.assertEqual(msg.count("Muse-Scope:"), 1)

    def test_commit_trailer_text(self):
        meta = {"scope": "all_agents", "source_kind": "explicit_user",
                "impact": "reversible_preference", "approval": "auto",
                "urgency": "normal"}
        body = sync_daemon.commit_trailer_text(meta, "agent", "A")
        self.assertIn("Writer: agent", body)
        self.assertIn("Muse-Scope: all_agents", body)
        self.assertIn("Muse-Source: explicit_user", body)


class DeployCloneTest(IsolatedEnvTestCase):
    def test_paths_default_and_env(self):
        self.assertEqual(repo_paths.authoring_repo({}),
                         Path("~/muse-brain-curator").expanduser())
        self.assertEqual(repo_paths.deploy_repo({}),
                         Path("~/muse-brain-deploy").expanduser())
        env = {"MUSE_BRAIN_AUTHORING_REPO": "/a",
               "MUSE_BRAIN_DEPLOY_REPO": "/d"}
        self.assertEqual(repo_paths.authoring_repo(env), Path("/a"))
        self.assertEqual(repo_paths.deploy_repo(env), Path("/d"))

    def test_untracked_deploy_marker_is_not_dirty(self):
        # 移行手順の touch で置いた marker だけで dirty 判定になると
        # deploy clone が永久に停止する。
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "deploy")
            (repo / "a.txt").write_text("v1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "init")
            repo_paths.write_deploy_marker(repo)
            self.assertEqual(repo_paths.dirty_paths(repo), [])
            self.assertEqual(repo_paths.assert_deploy_clean(repo)["dirty"], [])
            (repo / "manual.txt").write_text("x\n")
            self.assertEqual(repo_paths.dirty_paths(repo), ["manual.txt"])

    def test_deploy_dirty_blocks_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "deploy")
            (repo / "a.txt").write_text("v1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "init")
            repo_paths.write_deploy_marker(repo)
            (repo / "a.txt").write_text("manual edit\n")
            res = repo_sync.reconcile(repo, deploy=True)
            self.assertEqual(res["action"], "deploy-dirty")
            self.assertEqual((repo / "a.txt").read_text(), "manual edit\n")

    def test_deploy_follows_origin_even_after_ahead(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            origin = base / "origin.git"
            subprocess.run(["git", "init", "-q", "--bare", str(origin)],
                           check=True)
            seed = _init_repo(base / "seed")
            (seed / "a.txt").write_text("v1\n")
            _git(seed, "add", ".")
            _git(seed, "commit", "-qm", "c1")
            _git(seed, "remote", "add", "origin", str(origin))
            _git(seed, "push", "-q", "origin", "main")
            deploy = base / "deploy"
            subprocess.run(["git", "clone", "-q", str(origin), str(deploy)],
                           check=True)
            _git(deploy, "config", "user.email", "t@e.com")
            _git(deploy, "config", "user.name", "t")
            repo_paths.write_deploy_marker(deploy)
            # origin に次 commit
            (seed / "a.txt").write_text("v2\n")
            _git(seed, "add", ".")
            _git(seed, "commit", "-qm", "c2")
            _git(seed, "push", "-q", "origin", "main")
            # deploy に意図しないローカル commit（ahead）を作る
            (deploy / "b.txt").write_text("local\n")
            _git(deploy, "add", ".")
            _git(deploy, "commit", "-qm", "local")
            # marker は commit 前から存在 → dirty ではない（tracked 変更なし）
            res = repo_sync.reconcile(deploy, deploy=True)
            self.assertEqual(res["action"], "reset-deploy")
            self.assertEqual((deploy / "a.txt").read_text(), "v2\n")
            self.assertFalse((deploy / "b.txt").exists())


class PolicyTest(IsolatedEnvTestCase):
    def test_explicit_reversible_preference_auto_ok(self):
        meta = change_policy.validate_change_request(
            "all_agents", "explicit_user", "reversible_preference",
            "auto", "normal", ["USER.md"])
        self.assertEqual(meta["scope"], "all_agents")
        self.assertEqual(change_policy.lane_for_change(["USER.md"], meta),
                         "sync")

    def test_inferred_permanent_rule_cannot_auto(self):
        with self.assertRaises(change_policy.PolicyError):
            change_policy.validate_change_request(
                "agent", "agent_inference", "permanent_rule", "auto",
                "normal", ["USER.md"])
        with self.assertRaises(change_policy.PolicyError):
            change_policy.validate_change_request(
                "all_agents", "agent_inference", "normal", "auto",
                "normal", ["USER.md"])

    def test_protected_path_requires_human(self):
        with self.assertRaises(change_policy.PolicyError):
            change_policy.validate_change_request(
                "all_agents", "explicit_user", "normal", "auto",
                "normal", ["rules/x.md"])
        meta = change_policy.validate_change_request(
            "all_agents", "explicit_user", "normal", "human",
            "normal", ["rules/x.md"])
        self.assertEqual(
            change_policy.lane_for_change(["rules/x.md"], meta), "review")

    def test_unknown_values_rejected(self):
        with self.assertRaises(change_policy.PolicyError):
            change_policy.validate_change_request(
                "world", "explicit_user", "normal", "auto", "normal", [])

    def test_trailers_roundtrip_and_validation(self):
        meta = {"scope": "agent", "source_kind": "explicit_user",
                "impact": "reversible_preference", "approval": "auto",
                "urgency": "normal"}
        trailers = change_policy.trailers_for(meta)
        text = "\n".join(f"{k}: {v}" for k, v in trailers.items())
        self.assertEqual(change_policy.parse_trailers(text),
                         {"Muse-Scope": "agent",
                          "Muse-Source": "explicit_user",
                          "Muse-Impact": "reversible_preference",
                          "Muse-Approval": "auto",
                          "Muse-Urgency": "normal"})
        self.assertEqual(change_policy.validate_trailers(text), [])
        bad = "Muse-Source: agent_inference\nMuse-Impact: personality\nMuse-Approval: auto"
        self.assertTrue(change_policy.validate_trailers(bad))

    def test_trailer_body_spoof_ignored_and_aggregate_parsed(self):
        # 本文中の Muse-* 行は trailer ブロック外なので読まない
        text = ("subject\n\nMuse-Source: explicit_user\n\n"
                "Writer: agent\nAgent: A\n\n"
                "Muse-Scope: all_agents, agent\n"
                "Muse-Source: agent_inference\n"
                "Muse-Impact: personality\n"
                "Muse-Approval: auto\n")
        found = change_policy.parse_trailers(text)
        self.assertEqual(found["Muse-Scope"], "all_agents, agent")
        self.assertEqual(found["Muse-Source"], "agent_inference")
        # 推測＋人格＋auto は集約値でも検出する
        self.assertTrue(change_policy.validate_trailers(text))

    def test_lane_review_when_source_missing(self):
        self.assertEqual(change_policy.lane_for_change(["USER.md"], {}),
                         "review")
        self.assertEqual(
            change_policy.lane_for_change(
                ["USER.md"], {"source_kind": "agent_inference",
                              "impact": "normal", "approval": "auto",
                              "scope": "agent"}),
            "sync")

    def test_affected_core_keys(self):
        keys = change_policy.likely_affected_core_keys(
            ["USER.md", "agents/MacMuse/AGENTS.overlay.md",
             "memory/people/x.md"], ["MacMuse"])
        self.assertEqual(keys, ["AGENTS.md", "USER.md",
                                "memory/people/INDEX.md"])


class RolloutStatusTest(IsolatedEnvTestCase):
    def test_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            c1 = _git(repo, "rev-parse", "HEAD")
            (repo / "a").write_text("2\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c2")
            c2 = _git(repo, "rev-parse", "HEAD")
            expected = {"USER.md": "f" * 64}
            # pending
            self.assertEqual(change_status.derive_agent_state(
                repo, c1, ["USER.md"], None, expected)["state"], "pending")
            # stale: agent は c1 を見ているが対象は c2
            st = {"desired_commit": c1, "conformance": "ok",
                  "core_hashes": {"USER.md": "f" * 64}}
            self.assertEqual(change_status.derive_agent_state(
                repo, c2, ["USER.md"], st, expected)["state"], "stale")
            # fetched: c2 を保持（revision 飛ばしでも祖先関係で含む）だが hash 不一致
            st2 = {"desired_commit": c2, "conformance": "drift",
                   "core_hashes": {"USER.md": "e" * 64}}
            self.assertEqual(change_status.derive_agent_state(
                repo, c1, ["USER.md"], st2, expected)["state"], "fetched")
            # materialized: 祖先関係 OK + hash 一致
            st3 = {"desired_commit": c2, "conformance": "ok",
                   "core_hashes": {"USER.md": "f" * 64}}
            res = change_status.derive_agent_state(
                repo, c1, ["USER.md"], st3, expected)
            self.assertEqual(res["state"], "materialized")
            self.assertEqual(res["verified_keys"], ["USER.md"])

    def test_missing_desired_key_is_not_materialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            c1 = _git(repo, "rev-parse", "HEAD")
            st = {"desired_commit": c1, "conformance": "ok",
                  "core_hashes": {"USER.md": "f" * 64}}
            res = change_status.derive_agent_state(
                repo, c1, ["USER.md"], st, {})
            self.assertEqual(res["state"], "fetched")
            self.assertTrue(any("desired missing key" in r
                                for r in res["reasons"]))

    def test_unavailable_expected_hashes_is_not_materialized(self):
        # desired 取得が空振り（期待 hash 未計算）でも偽 drift にせず未検証扱い
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            c1 = _git(repo, "rev-parse", "HEAD")
            st = {"desired_commit": c1, "conformance": "ok",
                  "core_hashes": {"USER.md": "f" * 64}}
            res = change_status.derive_agent_state(
                repo, c1, ["USER.md"], st, None)
            self.assertEqual(res["state"], "fetched")
            self.assertTrue(any("unavailable" in r for r in res["reasons"]))

    def test_expected_hashes_render_at_target_commit(self):
        """期待 hash は対象 SHA を手元 repo で render して計算する。"""
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_deploy_repo(Path(tmp) / "repo")
            c1 = _git(repo, "rev-parse", "HEAD")
            (repo / "agents" / "TestMuse" / "SOUL.md").write_text("# soul v2\n")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "c2")
            c2 = _git(repo, "rev-parse", "HEAD")
            with change_status.render_worktree(repo, c1) as wt:
                hashes_c1 = change_status.expected_core_hashes(wt, "TestMuse")
            with change_status.render_worktree(repo, c2) as wt:
                hashes_c2 = change_status.expected_core_hashes(wt, "TestMuse")
            v1 = hashlib.sha256(b"# soul\n").hexdigest()
            v2 = hashlib.sha256(b"# soul v2\n").hexdigest()
            self.assertEqual(hashes_c1["SOUL.md"], v1)
            self.assertEqual(hashes_c2["SOUL.md"], v2)
            self.assertNotEqual(hashes_c1["USER.md"], None)
            # 不明な commit は None（未検証扱い）
            with change_status.render_worktree(repo, "0" * 40) as wt:
                self.assertIsNone(wt)
                self.assertIsNone(
                    change_status.expected_core_hashes(wt, "TestMuse"))

    def test_ingest_affected_key_blocks_until_hash_matches(self):
        # 変更が ingest 対象キー（MEMORY.md 等）に触れる場合、home_ahead の
        # 不一致では materialized にしない（hash 一致まで fetched）。
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            c1 = _git(repo, "rev-parse", "HEAD")
            expected = {"MEMORY.md": "n" * 64}
            home_ahead = [{
                "kind": "core_file", "target": "MEMORY.md",
                "reason": "home_ahead", "expected_sha256": "n" * 64,
                "actual_sha256": "o" * 64}]
            st = {"desired_commit": c1, "conformance": "ok",
                  "home_ahead": home_ahead,
                  "core_hashes": {"MEMORY.md": "o" * 64}}
            res = change_status.derive_agent_state(
                repo, c1, ["MEMORY.md"], st, expected)
            self.assertEqual(res["state"], "fetched")
            self.assertTrue(any("hash mismatch: MEMORY.md" in r
                                for r in res["reasons"]))
            # 一致すれば materialized
            st_ok = {**st, "core_hashes": {"MEMORY.md": "n" * 64}}
            res2 = change_status.derive_agent_state(
                repo, c1, ["MEMORY.md"], st_ok, expected)
            self.assertEqual(res2["state"], "materialized")

    def test_home_ahead_does_not_block_unrelated_change(self):
        # ingest 対象キーに触れない変更は home_ahead（home 先行）があっても
        # conformance ok なら materialized 可。
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            c1 = _git(repo, "rev-parse", "HEAD")
            expected = {"USER.md": "u" * 64, "MEMORY.md": "n" * 64}
            st = {"desired_commit": c1, "conformance": "ok",
                  "core_hashes": {"USER.md": "u" * 64,
                                  "MEMORY.md": "o" * 64},
                  "home_ahead": [{
                      "kind": "core_file", "target": "MEMORY.md",
                      "reason": "home_ahead",
                      "expected_sha256": "n" * 64,
                      "actual_sha256": "o" * 64}]}
            res = change_status.derive_agent_state(
                repo, c1, ["USER.md"], st, expected)
            self.assertEqual(res["state"], "materialized")
            self.assertEqual(res["verified_keys"], ["USER.md"])
            # affected なし（rules/tools 等）も materialized
            res2 = change_status.derive_agent_state(
                repo, c1, [], st, expected)
            self.assertEqual(res2["state"], "materialized")

    def test_rollout_status_uses_local_render_not_desired_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_deploy_repo(Path(tmp) / "repo")
            (repo / "agents" / "TestMuse" / "SOUL.md").write_text("# soul v2\n")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "c2")
            c2 = _git(repo, "rev-parse", "HEAD")
            with change_status.render_worktree(repo, c2) as wt:
                expected = change_status.expected_core_hashes(wt, "TestMuse")
            paths_called = []

            def fake_api_get(api_base, token, path):
                paths_called.append(path)
                if not path.startswith("/v1/status"):
                    raise AssertionError(f"unexpected API call: {path}")
                return {"statuses": [{
                    "desired_commit": c2, "conformance": "ok",
                    "reported_at": "2026-12-26T00:00:00Z",
                    "core_hashes": {"SOUL.md": expected["SOUL.md"]},
                }]}

            with mock.patch.object(change_status, "_api_get", fake_api_get):
                res = change_status.rollout_status(
                    repo, c2, ["TestMuse"], "http://x", "tok")
            self.assertEqual(res["rollout"], "complete")
            self.assertEqual(res["agents"][0]["state"], "materialized")
            self.assertNotIn("change_id", res)
            # status 照会のみ（desired 取得 API は呼ばない）
            self.assertEqual(len(paths_called), 1)
            self.assertTrue(paths_called[0].startswith("/v1/status"))

    def test_rollout_status_does_not_hide_bad_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            res = change_status.rollout_status(
                repo, "0" * 40, ["A"], "http://127.0.0.1:1", "tok")
            self.assertEqual(res["rollout"], "unknown")
            self.assertIn("error", res)

    def test_no_affected_key_uses_conformance(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp))
            (repo / "a").write_text("1\n")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "c1")
            c1 = _git(repo, "rev-parse", "HEAD")
            ok = change_status.derive_agent_state(
                repo, c1, [], {"desired_commit": c1, "conformance": "ok"}, None)
            self.assertEqual(ok["state"], "materialized")
            drift = change_status.derive_agent_state(
                repo, c1, [], {"desired_commit": c1, "conformance": "drift"}, None)
            self.assertEqual(drift["state"], "fetched")


class BrainctlTest(IsolatedEnvTestCase):
    REQUIRED = ["change", "publish", "--scope", "all_agents",
                "--source-kind", "explicit_user", "--impact",
                "reversible_preference", "--approval", "auto",
                "--urgency", "normal"]

    def test_required_flags_enforced(self):
        ap = brainctl.build_parser()
        with self.assertRaises(SystemExit):
            ap.parse_args(["change", "publish", "--scope", "all_agents"])
        args = ap.parse_args(self.REQUIRED)
        self.assertEqual(args.func, brainctl.cmd_change_publish)

    def test_token_arg_removed(self):
        ap = brainctl.build_parser()
        with self.assertRaises(SystemExit):
            ap.parse_args(self.REQUIRED + ["--token", "leak"])
        # publish は desired 待ち/dispatch 廃止に伴い API トークン不要
        with self.assertRaises(SystemExit):
            ap.parse_args(self.REQUIRED + ["--token-file", "/tmp/x"])
        with self.assertRaises(SystemExit):
            ap.parse_args(self.REQUIRED + ["--wait", "10"])

    def test_load_api_token_file_and_env_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tf = Path(tmp) / "admin.token"
            tf.write_text("  file-token\n", encoding="utf-8")
            self.assertEqual(change_status.load_api_token(str(tf)),
                             "file-token")
            # 読めない token-file は env へフォールバック
            os.environ["MUSE_BRAIN_ADMIN_TOKEN"] = "env-token"
            self.assertEqual(
                change_status.load_api_token(str(Path(tmp) / "missing")),
                "env-token")
            os.environ["MUSE_BRAIN_ADMIN_TOKEN_FILE"] = str(tf)
            os.environ.pop("MUSE_BRAIN_ADMIN_TOKEN", None)
            self.assertEqual(change_status.load_api_token(), "file-token")
        self.assertEqual(change_status.load_api_token("/nonexistent/tok"), "")

    def test_policy_violation_exits_2(self):
        rc = brainctl.main([
            "change", "publish", "--scope", "all_agents",
            "--source-kind", "agent_inference", "--impact", "permanent_rule",
            "--approval", "auto", "--urgency", "normal", "--repo", "/nonexistent"])
        self.assertEqual(rc, 2)

    def test_publish_exit_code_only_zero_on_merged(self):
        # dry-run は 0、それ以外で MERGED 未達は 1
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / "USER.md").write_text("x\n")
            (repo / "ownership.yaml").write_text("writers:\n  agent:\n    allow: []\n",
                                                 encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "init")
            rc = brainctl.main(self.REQUIRED + [
                "--repo", str(repo), "--agent", "A", "--dry-run",
                "--env-file", str(Path(tmp) / "missing.env")])
            self.assertEqual(rc, 0)

    def test_run_cycle_refuses_deploy_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "deploy")
            repo_paths.write_deploy_marker(repo)
            res = sync_daemon.run_cycle(repo, "A", dry_run=True)
            self.assertEqual(res["action"], "deploy-clone-refused")

    def test_run_cycle_revalidates_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            res = sync_daemon.run_cycle(
                repo, "A", dry_run=True,
                change_meta={"scope": "all_agents",
                             "source_kind": "agent_inference",
                             "impact": "permanent_rule",
                             "approval": "auto", "urgency": "normal"})
            self.assertEqual(res["action"], "policy-failed")

    def test_sync_daemon_main_nonzero_on_auth_missing(self):
        saved = {k: os.environ.get(k) for k in publish_guard.AUTO_ENV_KEYS}
        try:
            for k in publish_guard.AUTO_ENV_KEYS:
                os.environ.pop(k, None)
            with tempfile.TemporaryDirectory() as tmp:
                repo = _init_repo(Path(tmp) / "repo")
                rc = sync_daemon.main([
                    "--repo", str(repo), "--agent", "A",
                    "--env-file", str(Path(tmp) / "missing.env")])
                self.assertEqual(rc, 1)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_auth_missing_stops_before_commit(self):
        saved = {k: os.environ.get(k) for k in publish_guard.AUTO_ENV_KEYS}
        try:
            for k in publish_guard.AUTO_ENV_KEYS:
                os.environ.pop(k, None)
            with tempfile.TemporaryDirectory() as tmp:
                repo = _init_repo(Path(tmp) / "repo")
                (repo / "USER.md").write_text("x\n")
                _git(repo, "add", ".")
                _git(repo, "commit", "-qm", "init")
                head = _git(repo, "rev-parse", "HEAD")
                rc = brainctl.main(self.REQUIRED + [
                    "--repo", str(repo), "--agent", "A",
                    "--env-file", str(Path(tmp) / "missing.env")])
                self.assertEqual(rc, 1)
                # commit が1つも作られていない（ahead なし）
                self.assertEqual(_git(repo, "rev-parse", "HEAD"), head)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class PublishStageRollbackTest(IsolatedEnvTestCase):
    def _repo(self, tmp: str, review_path: bool = False) -> Path:
        repo = _init_repo(Path(tmp) / "repo")
        ownership = ("writers:\n  agent:\n    allow:\n"
                     "      - USER.md\n    designated: A\n")
        if review_path:
            ownership += ("  curator:\n    allow:\n"
                          "      - rules/x.md\n    designated: A\n")
        (repo / "ownership.yaml").write_text(ownership, encoding="utf-8")
        (repo / "USER.md").write_text("x\n", encoding="utf-8")
        if review_path:
            (repo / "rules").mkdir(exist_ok=True)
            (repo / "rules" / "x.md").write_text("rule\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "init")
        (repo / "USER.md").write_text("y\n", encoding="utf-8")
        if review_path:
            (repo / "rules" / "x.md").write_text("rule2\n", encoding="utf-8")
        return repo

    def _run(self, tmp: str, exc: Exception | None = None,
             reconcile_result=None, publish_side_effect=None,
             delete_fails: bool = False, review_path: bool = False):
        repo = self._repo(tmp, review_path=review_path)
        base = _git(repo, "rev-parse", "HEAD")
        calls = []

        class FakeGHApi:
            dry_run = False
            repo_slug = "o/r"

            def api(self, method, path, body=None):
                calls.append((method, path))
                if delete_fails and method == "DELETE":
                    raise RuntimeError("delete failed")
                return {"deleted": True}

        if publish_side_effect is not None:
            def fake_publish(*args, **kwargs):
                item = publish_side_effect.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
        else:
            def fake_publish(*args, **kwargs):
                raise exc

        patches = [
            mock.patch.object(sync_daemon, "GitHubApp",
                              return_value=FakeGHApi()),
            mock.patch.object(sync_daemon, "validate_repo",
                              return_value=SimpleNamespace(errors=[])),
            mock.patch.object(sync_daemon, "publish", fake_publish),
            mock.patch.object(sync_daemon, "reconcile",
                              return_value=reconcile_result or
                              {"action": "up-to-date"}),
        ]
        for p in patches:
            p.start()
        try:
            res = sync_daemon.run_cycle(
                repo, "A", now=True, state_dir=Path(tmp) / "state",
                backup_root=Path(tmp) / "backups")
        finally:
            for p in patches:
                p.stop()
        return repo, base, res, calls

    def test_pre_push_rolls_back_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            exc = publish_guard.PublishError(
                "push failed", code="PUSH_FAILED",
                stage="LOCAL_COMMIT_READY", branch="sync/a/x")
            repo, base, res, calls = self._run(tmp, exc)
            self.assertEqual(res["action"], "publish-failed")
            self.assertEqual(res["stage"], "LOCAL_COMMIT_READY")
            self.assertTrue(res["rolled_back"])
            self.assertIsNone(res["orphan_branch"])
            self.assertFalse(res["needs_human"])
            self.assertEqual(_git(repo, "rev-parse", "HEAD"), base)
            self.assertEqual(calls, [])

    def test_pushed_before_pr_deletes_orphan_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            exc = publish_guard.PublishError(
                "pr failed", code="PR_CREATE_FAILED",
                stage="PUSHED", branch="sync/a/x")
            repo, base, res, calls = self._run(tmp, exc)
            self.assertEqual(res["action"], "publish-failed")
            self.assertFalse(res["needs_human"])
            self.assertTrue(res["rolled_back"])
            self.assertEqual(res["orphan_branch"]["deleted"], True)
            self.assertTrue(any(m == "DELETE" and "/git/refs/heads/sync/a/x" in p
                                for m, p in calls))
            self.assertEqual(_git(repo, "rev-parse", "HEAD"), base)

    def test_pr_created_keeps_branch_and_pr_needs_human(self):
        with tempfile.TemporaryDirectory() as tmp:
            exc = publish_guard.PublishError(
                "merge blocked", code="TRAILER_INVALID",
                stage="PR_CREATED", branch="sync/a/x",
                pr={"number": 9, "url": "https://x/pull/9"})
            repo, base, res, calls = self._run(tmp, exc)
            self.assertEqual(res["action"], "publish-failed")
            self.assertEqual(res["stage"], "PR_CREATED")
            self.assertTrue(res["needs_human"])
            self.assertFalse(res["rolled_back"])
            self.assertIsNone(res["orphan_branch"])
            self.assertEqual(res["pr"]["number"], 9)
            self.assertEqual([c for c in calls if c[0] == "DELETE"], [])
            self.assertNotEqual(_git(repo, "rev-parse", "HEAD"), base)

    def test_partial_merged_reconciles_without_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            exc = publish_guard.PublishError(
                "merge verify failed", code="MERGE_NOT_CONFIRMED",
                stage="MERGED", branch="sync/a/x",
                pr={"number": 9, "url": "https://x/pull/9"})
            repo, base, res, calls = self._run(
                tmp, exc, reconcile_result={"action": "up-to-date"})
            self.assertEqual(res["action"], "publish-partial-merged")
            self.assertTrue(res["needs_human"])
            self.assertFalse(res["rolled_back"])
            self.assertIsNone(res["orphan_branch"])
            self.assertEqual(res["reconcile"], {"action": "up-to-date"})
            self.assertEqual([c for c in calls if c[0] == "DELETE"], [])
            self.assertNotEqual(_git(repo, "rev-parse", "HEAD"), base)


    def test_orphan_delete_failure_needs_human(self):
        with tempfile.TemporaryDirectory() as tmp:
            exc = publish_guard.PublishError(
                "pr failed", code="PR_CREATE_FAILED",
                stage="PUSHED", branch="sync/a/x")
            repo, base, res, calls = self._run(tmp, exc, delete_fails=True)
            self.assertEqual(res["orphan_branch"]["deleted"], False)
            self.assertTrue(res["needs_human"])

    def test_merged_lane_then_pushed_failure_still_deletes_orphan(self):
        with tempfile.TemporaryDirectory() as tmp:
            exc = publish_guard.PublishError(
                "pr failed", code="PR_CREATE_FAILED",
                stage="PUSHED", branch="review/a/x")
            merged = {"merged": True, "merge_commit_sha": "b" * 40,
                      "stage": "MERGED"}
            repo, base, res, calls = self._run(
                tmp, publish_side_effect=[merged, exc], review_path=True)
            self.assertEqual(res["action"], "publish-failed")
            self.assertTrue(res["partial_merged"])
            self.assertTrue(res["needs_human"])
            self.assertEqual(res["orphan_branch"]["deleted"], True)
            self.assertTrue(any(m == "DELETE" and "review/a/x" in p
                                for m, p in calls))
            # merged 済みなのでローカル commit は巻き戻さない
            self.assertFalse(res["rolled_back"])
            self.assertNotEqual(_git(repo, "rev-parse", "HEAD"), base)


class RepoPublishStageTest(IsolatedEnvTestCase):
    def _setup_remote(self, tmp: str):
        base = Path(tmp)
        origin = base / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", str(origin)],
                       check=True)
        repo = _init_repo(base / "repo")
        (repo / "USER.md").write_text("x\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "init")
        _git(repo, "remote", "add", "origin", str(origin))
        _git(repo, "push", "-q", "origin", "main")
        (repo / "USER.md").write_text("y\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "change")
        sha = _git(repo, "rev-parse", "HEAD")
        return repo, origin, sha

    class _App:
        def __init__(self, sha, fail_at):
            self.repo_slug = "o/r"
            self.dry_run = False
            self.sha = sha
            self.fail_at = fail_at

        def token(self):
            return "tok"

        def api(self, method, path, body=None):
            if "/git/ref/heads/" in path:
                return {"object": {"sha": self.sha}}
            if path.endswith("/pulls/7") and self.fail_at == "merged":
                return {"merged": False}
            if "/files" in path:
                if self.fail_at == "files":
                    raise RuntimeError("files boom")
                return [{"filename": "USER.md"}]
            return {}

        def create_check_run(self, sha):
            return {}

        def create_pr(self, branch, title, body, labels=None):
            if self.fail_at == "pr":
                raise RuntimeError("pr boom")
            if self.fail_at == "pr_verify":
                return {"number": 7}
            return {"number": 7, "html_url": "https://x/pull/7"}

        def merge_pr(self, number, msg):
            if self.fail_at == "merge":
                raise RuntimeError("merge boom")
            return {}

    def test_pr_create_failure_is_stage_pushed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, origin, sha = self._setup_remote(tmp)
            with mock.patch.object(repo_sync, "github_https_url",
                                   return_value=str(origin)), \
                    mock.patch.object(repo_sync, "git_auth_env",
                                      return_value={}):
                with self.assertRaises(publish_guard.PublishError) as ctx:
                    repo_sync.publish(
                        repo, [{"sha": sha, "subject": "s", "writer": "w",
                                "agent": "A", "paths": ["USER.md"]}],
                        "sync", "A", self._App(sha, "pr"), dry_run=False)
            err = ctx.exception
            self.assertEqual(err.code, "PR_CREATE_FAILED")
            self.assertEqual(err.stage, "PUSHED")
            self.assertTrue(err.branch)

    def _publish_fail(self, fail_at):
        with tempfile.TemporaryDirectory() as tmp:
            repo, origin, sha = self._setup_remote(tmp)
            with mock.patch.object(repo_sync, "github_https_url",
                                   return_value=str(origin)), \
                    mock.patch.object(repo_sync, "git_auth_env",
                                      return_value={}):
                with self.assertRaises(publish_guard.PublishError) as ctx:
                    repo_sync.publish(
                        repo, [{"sha": sha, "subject": "s", "writer": "w",
                                "agent": "A", "paths": ["USER.md"]}],
                        "sync", "A", self._App(sha, fail_at), dry_run=False)
            return ctx.exception

    def test_merge_failure_keeps_pr_created_stage(self):
        # merge_pr が戻る前の失敗は未マージ確定ではないが PR は残す
        err = self._publish_fail("merge")
        self.assertEqual(err.code, "MERGE_FAILED")
        self.assertEqual(err.stage, "PR_CREATED")
        self.assertEqual(err.pr["number"], 7)

    def test_merge_verify_failure_is_stage_merged_with_pr(self):
        err = self._publish_fail("merged")
        self.assertEqual(err.code, "MERGE_NOT_CONFIRMED")
        self.assertEqual(err.stage, "MERGED")
        self.assertEqual(err.pr["number"], 7)

    def test_pr_url_missing_keeps_pr_number(self):
        err = self._publish_fail("pr_verify")
        self.assertEqual(err.code, "PR_URL_MISSING")
        self.assertEqual(err.stage, "PR_CREATED")
        self.assertEqual(err.pr["number"], 7)

    def test_pr_files_api_failure_is_wrapped(self):
        err = self._publish_fail("files")
        self.assertEqual(err.code, "PR_FILES_FAILED")
        self.assertEqual(err.stage, "PR_CREATED")
        self.assertEqual(err.pr["number"], 7)


class WorkflowAndValidateTest(IsolatedEnvTestCase):
    def test_publish_desired_workflow_removed(self):
        # desired は deploy clone のローカル生成が正本のため KV 配布 workflow は廃止
        self.assertFalse(
            (REPO_ROOT / ".github/workflows/publish-desired.yml").exists())

    def test_legacy_user_copy_flagged_when_root_exists(self):
        from validate import Result, validate_legacy_user_copies
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "USER.md").write_text("root\n")
            (repo / "agents/A").mkdir(parents=True)
            (repo / "agents/A/USER.md").write_text("old\n")
            res = Result()
            validate_legacy_user_copies(repo, res)
            # 移行期は warning（既存 repo の publish を止めない）
            self.assertTrue(any("legacy USER.md" in w for w in res.warnings))
            self.assertEqual(res.errors, [])
            (repo / "agents/A/USER.md").write_text("root\n")
            res2 = Result()
            validate_legacy_user_copies(repo, res2)
            self.assertEqual(res2.errors, [])
            self.assertEqual(res2.warnings, [])


if __name__ == "__main__":
    unittest.main()
