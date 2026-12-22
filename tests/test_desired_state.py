"""desired_state.py（#74 フェーズ1）のテスト。"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import desired_state  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo(root: Path) -> Path:
    _write(root / ".gitignore", "build/\n__pycache__/\n")
    _write(root / "AGENTS.md", "# agents\n")
    _write(root / "USER.md", "# user\n")
    _write(root / "ownership.yaml", "version: 2\nwriters: {}\n")
    _write(root / "config" / "brain.yaml", "phase: 0\n")
    _write(root / "config" / "hooks.yaml", """\
hooks:
  - id: muse-brain-heal
    poll_sec: 300
    script: muse-brain-heal.sh
    wake_summary: heal summary
    slot: {kind: poll}
    wake_prompt: "heal failed ({agent})"
    report_condition: failure only
    monitored_by_heartbeat: true
  - id: muse-brain-curator
    poll_sec: 900
    script: muse-brain-curator.sh
    wake_summary: curator summary
    slot: {kind: central_cron, cron_utc: "17 */6 * * *", timezone: UTC}
    wake_prompt: "curator failed ({agent})"
    report_condition: central only
    execution: central
    centralized: true
    monitored_by_heartbeat: false
""")
    _write(root / "tools-dist" / "hooks" / "muse-brain-heal.sh",
           "#!/usr/bin/env bash\n# poll=300秒\n")
    _write(root / "tools-dist" / "hooks" / "muse-brain-curator.sh",
           "#!/usr/bin/env bash\n# poll=900秒\n")
    _write(root / "tools-dist" / "hooks" / "snapshot.py", "# snapshot\n")
    _write(root / "tools-dist" / "hooks" / "README.md", "# readme\n")
    agent = root / "agents" / "TestAgent"
    _write(agent / "SOUL.md", "# soul\n")
    _write(agent / "IDENTITY.md", "# identity\n")
    _write(agent / "memory" / "sources" / "recent.md", "recent\n")
    _write(agent / "memory" / "sources" / "index.md", "index\n")
    # config/skills.yaml は意図的に作らない（捏造しないことの確認用）
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "t"],
                   check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email",
                    "t@example.com"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "init"],
                   check=True)
    return root


class DesiredStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = make_repo(Path(self.tmp.name) / "repo")

    def tearDown(self):
        self.tmp.cleanup()

    def test_schema_commit_hooks_scripts_core_files(self):
        state = desired_state.build_desired_state(self.repo, "TestAgent")
        self.assertEqual(state["schema"], 2)
        self.assertEqual(state["agent"], "TestAgent")
        head = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(state["commit"], head)
        self.assertFalse(state["dirty"])

        hooks = {h["id"]: h for h in state["hooks"]}
        self.assertEqual(hooks["muse-brain-heal"]["execution"], "local")
        self.assertFalse(hooks["muse-brain-heal"]["centralized"])
        curator = hooks["muse-brain-curator"]
        self.assertEqual(curator["execution"], "central")
        self.assertTrue(curator["centralized"])
        self.assertFalse(curator["monitored_by_heartbeat"])
        script = self.repo / "tools-dist/hooks/muse-brain-curator.sh"
        self.assertEqual(
            curator["script_sha256"],
            hashlib.sha256(script.read_bytes()).hexdigest())

        scripts = {s["path"]: s["sha256"] for s in state["scripts"]}
        self.assertEqual(
            set(scripts),
            {"tools-dist/hooks/muse-brain-curator.sh",
             "tools-dist/hooks/muse-brain-heal.sh",
             "tools-dist/hooks/snapshot.py"})
        for rel, digest in scripts.items():
            self.assertEqual(
                digest,
                hashlib.sha256((self.repo / rel).read_bytes()).hexdigest())

        core = {c["key"]: c for c in state["core_files"]}
        # key は home 相対の固定パス、sha256 は repo 側生成元の hash。
        expected_sources = {
            "AGENTS.md": "build/AGENTS.TestAgent.md",
            "SOUL.md": "agents/TestAgent/SOUL.md",
            "IDENTITY.md": "agents/TestAgent/IDENTITY.md",
            "USER.md": "USER.md",
            "MEMORY.md": "build/MEMORY.TestAgent.md",
            "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md":
                "build/SUMMARY.TestAgent.md",
            "memory/people/INDEX.md": "build/PEOPLE_INDEX.TestAgent.md",
            "memory/groups/INDEX.md": "build/GROUPS_INDEX.TestAgent.md",
            "config/skills.yaml": "agents/TestAgent/config/skills.yaml",
        }
        for key, source in expected_sources.items():
            if not (self.repo / source).is_file():
                self.assertNotIn(key, core, source)
                continue
            self.assertIn(key, core)
            self.assertEqual(core[key]["source"], source)
            self.assertEqual(
                core[key]["sha256"],
                hashlib.sha256((self.repo / source).read_bytes()).hexdigest())
        self.assertEqual(core["AGENTS.md"]["method"], "copy")
        self.assertFalse(core["AGENTS.md"]["enabled"])
        self.assertTrue(core["SOUL.md"]["enabled"])
        self.assertEqual(core["memory/people/INDEX.md"]["method"], "symlink")
        self.assertEqual(core["memory/groups/INDEX.md"]["method"], "symlink")
        # 存在しない生成元（TOOLS.md / config/skills.yaml）は載せない
        self.assertNotIn("TOOLS.md", core)
        self.assertNotIn("config/skills.yaml", core)
        # 時刻入り manifest は載せない
        self.assertNotIn("build/hot-manifest.TestAgent.json",
                         {c["source"] for c in state["core_files"]})

    def test_user_md_uses_root_source_not_agent_copy(self):
        # content-sync の user_md は root USER.md が正本（link._content_source）。
        _write(self.repo / "agents" / "TestAgent" / "USER.md",
               "# agent-specific user\n")
        state = desired_state.build_desired_state(self.repo, "TestAgent")
        core = {c["key"]: c for c in state["core_files"]}
        self.assertEqual(core["USER.md"]["source"], "USER.md")
        self.assertEqual(
            core["USER.md"]["sha256"],
            hashlib.sha256((self.repo / "USER.md").read_bytes()).hexdigest())

    def test_deterministic(self):
        first = desired_state.build_desired_state(self.repo, "TestAgent")
        second = desired_state.build_desired_state(self.repo, "TestAgent")
        self.assertEqual(first, second)

    def test_unknown_agent_rejected(self):
        with self.assertRaises(ValueError):
            desired_state.build_desired_state(self.repo, "NoSuchAgent")
        with self.assertRaises(ValueError):
            desired_state.build_desired_state(self.repo, "../etc")
        self.assertEqual(
            desired_state.main(
                ["--repo", str(self.repo), "--agent", "NoSuchAgent"]), 1)

    def test_main_out_file(self):
        out = Path(self.tmp.name) / "desired.json"
        rc = desired_state.main(
            ["--repo", str(self.repo), "--agent", "TestAgent",
             "--out", str(out)])
        self.assertEqual(rc, 0)
        state = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(state["schema"], 2)
        self.assertEqual(len(state["hooks"]), 2)

    def test_no_render_without_build(self):
        state = desired_state.build_desired_state(
            self.repo, "TestAgent", render_build=False)
        keys = {c["key"] for c in state["core_files"]}
        sources = {c.get("source") for c in state["core_files"]}
        self.assertFalse(any((s or "").startswith("build/") for s in sources))
        # render 無しでは build 生成元が無いので AGENTS.md は載せない。
        self.assertNotIn("AGENTS.md", keys)
        self.assertIn("SOUL.md", keys)


if __name__ == "__main__":
    unittest.main()
