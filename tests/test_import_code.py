"""tools/import_code.py のテスト（unittest。pytest 不要）。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import import_code  # noqa: E402


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True)


def make_repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "config", "user.name", "test")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    return root


SOURCE_FILES = {
    "tools/tool.py": "# v2\n",
    "tools/new_tool.py": "# new\n",
    "docs/guide.md": "# guide\n",
    "ownership.yaml": "designated: example-agent\n",
    "config/modes.yaml": "agents: [example-agent]\n",
    "AGENTS.md": "# public agents\n",
    ".github/workflows/curator.yml": "on: schedule\n",
    "memory/facts/sample.md": "sample\n",
}

TARGET_FILES = {
    "tools/tool.py": "# v1 instance\n",
    "tools/instance_only.py": "# instance only\n",
    "ownership.yaml": "designated: real-agent\n",
    "config/modes.yaml": "agents: [real-agent]\n",
    "AGENTS.md": "# instance agents\n",
    "memory/facts/real.md": "real data\n",
    "agents/real-agent/USER.md": "real user\n",
}


class ImportCodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.source = make_repo(base / "public", SOURCE_FILES)
        self.target = make_repo(base / "instance", TARGET_FILES)

    def tearDown(self):
        self.tmp.cleanup()

    def test_code_path_classification(self):
        self.assertTrue(import_code.is_code_path("tools/tool.py"))
        self.assertTrue(import_code.is_code_path("skills/x/SKILL.md"))
        self.assertFalse(import_code.is_code_path("memory/facts/a.md"))
        self.assertFalse(import_code.is_code_path("agents/a/USER.md"))
        self.assertFalse(import_code.is_code_path("ownership.yaml"))
        self.assertFalse(import_code.is_code_path("config/modes.yaml"))
        self.assertFalse(import_code.is_code_path("AGENTS.md"))
        self.assertFalse(import_code.is_code_path("tools-registry/registry.yaml"))
        self.assertFalse(import_code.is_code_path("tools/import_phase1.py"))
        self.assertFalse(
            import_code.is_code_path(".github/workflows/curator.yml"))
        self.assertTrue(import_code.is_code_path(
            ".github/workflows/curator.yml", include_workflows=True))

    def test_import_updates_code_and_preserves_data(self):
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["added"],
                         ["docs/guide.md", "tools/new_tool.py"])
        self.assertEqual(planned["updated"], ["tools/tool.py"])
        self.assertEqual(planned["instance_only"], ["tools/instance_only.py"])
        self.assertEqual(planned["conflicts"], [])

        manifest = import_code.apply(
            self.source, self.target, planned, source_label="public")
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# v2\n")
        # 実データと instance 値は無傷
        self.assertEqual(
            (self.target / "memory/facts/real.md").read_text(), "real data\n")
        self.assertEqual(
            (self.target / "agents/real-agent/USER.md").read_text(),
            "real user\n")
        self.assertIn("real-agent",
                      (self.target / "ownership.yaml").read_text())
        self.assertIn("real-agent",
                      (self.target / "config/modes.yaml").read_text())
        self.assertEqual(
            (self.target / "AGENTS.md").read_text(), "# instance agents\n")
        # workflow は既定で取り込まない
        self.assertFalse(
            (self.target / ".github/workflows/curator.yml").exists())
        # manifest に pin と hash が記録される
        saved = json.loads(
            (self.target / import_code.MANIFEST_REL).read_text())
        self.assertEqual(saved["commit"], manifest["commit"])
        self.assertEqual(set(saved["files"]),
                         {"tools/tool.py", "tools/new_tool.py",
                          "docs/guide.md"})

    def test_check_detects_local_modification(self):
        planned = import_code.plan(self.source, self.target)
        import_code.apply(self.source, self.target, planned, "public")
        self.assertTrue(import_code.check(self.target)["ok"])
        (self.target / "tools/tool.py").write_text("# local hack\n")
        result = import_code.check(self.target)
        self.assertFalse(result["ok"])
        self.assertEqual(result["modified"], ["tools/tool.py"])

    def test_dirty_target_conflict(self):
        (self.target / "tools/tool.py").write_text("# uncommitted\n")
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["conflicts"], ["tools/tool.py"])
        rc = import_code.main([
            "--source", str(self.source), "--target", str(self.target)])
        self.assertEqual(rc, 1)
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# uncommitted\n")

    def test_uncommitted_source_change_not_imported(self):
        (self.source / "tools/tool.py").write_text("# uncommitted v3\n")
        planned = import_code.plan(self.source, self.target)
        import_code.apply(self.source, self.target, planned, "public")
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# v2\n")


if __name__ == "__main__":
    unittest.main()
