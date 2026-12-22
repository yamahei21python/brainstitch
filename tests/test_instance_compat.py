"""instance 互換（SOUL直下正本 / 鍵ファイル名明示指定）のテスト。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import github_app  # noqa: E402
import link as link_mod  # noqa: E402


def _soul_entry(repo: Path, agent: str = "TestAgent") -> dict:
    entries = {e["fixed"].name: e for e in link_mod.fixed_path_map(
        repo, Path("/home/example"), agent)}
    return entries["SOUL.md"]


class TestSoulRootCanonical(unittest.TestCase):
    def test_root_soul_wins_over_agent_soul(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "SOUL.md").write_text("# root soul\n", encoding="utf-8")
            agent = repo / "agents" / "TestAgent"
            agent.mkdir(parents=True)
            (agent / "SOUL.md").write_text("# agent soul\n",
                                           encoding="utf-8")
            entry = _soul_entry(repo)
            self.assertEqual(entry["target"], repo / "SOUL.md")
            self.assertEqual(
                link_mod._content_source(repo, "TestAgent", entry,
                                         "soul_md"),
                repo / "SOUL.md")

    def test_agent_soul_fallback_without_root(self):
        # 旧instance / サンプル（直下SOULなし）は従来どおり agent 配下
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            agent = repo / "agents" / "TestAgent"
            agent.mkdir(parents=True)
            (agent / "SOUL.md").write_text("# agent soul\n",
                                           encoding="utf-8")
            entry = _soul_entry(repo)
            self.assertEqual(entry["target"], agent / "SOUL.md")
            self.assertEqual(
                link_mod._content_source(repo, "TestAgent", entry,
                                         "soul_md"),
                agent / "SOUL.md")


class TestGithubKeyFileEnv(unittest.TestCase):
    def test_explicit_absolute_path(self):
        with tempfile.TemporaryDirectory() as td:
            key = Path(td) / "existing-key.pem"
            key.write_text("dummy\n", encoding="utf-8")
            with mock.patch.dict(os.environ,
                                 {"MUSE_BRAIN_KEY_FILE": str(key)}):
                self.assertEqual(github_app.key_path("TestAgent"), key)
                app = github_app.GitHubApp(
                    "TestAgent", repo_slug="example/repo",
                    app_id="1", installation_id="2")
                self.assertEqual(app.key_file, key)
                self.assertFalse(app.dry_run)

    def test_explicit_relative_name_under_config_dir(self):
        with mock.patch.dict(os.environ,
                             {"MUSE_BRAIN_KEY_FILE": "app-legacy.pem"}):
            self.assertEqual(
                github_app.key_path("TestAgent"),
                Path.home() / ".config" / "muse-brain" / "app-legacy.pem")

    def test_default_name_without_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MUSE_BRAIN_KEY_FILE", None)
            self.assertEqual(
                github_app.key_path("TestAgent"),
                Path.home() / ".config" / "muse-brain"
                / "app-testagent.pem")


if __name__ == "__main__":
    unittest.main()
