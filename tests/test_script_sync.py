"""script_sync（配布スクリプト同期＋登録整合）のテスト。"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import script_sync  # noqa: E402


def _write(path: Path, text: str, mode: int = 0o755) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.chmod(path, mode)


class ScriptSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.src = root / "dist"
        self.dest = root / "scripts"
        self.state = root / "state"
        _write(self.src / "agent_env_loader.sh", "# loader v1\n")
        _write(self.src / "muse-brain-heal.sh", "# heal v1\n")
        _write(self.src / "snapshot.py", "# snap v1\n")
        _write(self.src / "README.md", "not a script\n")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_no_diff_is_silent(self) -> None:
        first = script_sync.sync_scripts(self.src, self.dest, self.state)
        self.assertEqual(len(first["synced"]), 3)
        second = script_sync.sync_scripts(self.src, self.dest, self.state)
        self.assertEqual(second["synced"], [])
        self.assertEqual(second["unchanged"], 3)
        self.assertEqual(second["errors"], [])
        self.assertIsNone(second["backup"])

    def test_diff_deploys_with_backup_and_mode(self) -> None:
        script_sync.sync_scripts(self.src, self.dest, self.state)
        os.chmod(self.dest / "muse-brain-heal.sh", 0o700)
        _write(self.src / "muse-brain-heal.sh", "# heal v2\n")
        result = script_sync.sync_scripts(self.src, self.dest, self.state)
        self.assertEqual(result["synced"], ["muse-brain-heal.sh"])
        self.assertEqual(result["unchanged"], 2)
        self.assertEqual(
            (self.dest / "muse-brain-heal.sh").read_text(encoding="utf-8"),
            "# heal v2\n")
        self.assertEqual(
            script_sync._sha256(self.dest / "muse-brain-heal.sh"),
            script_sync._sha256(self.src / "muse-brain-heal.sh"))
        backup = Path(result["backup"]) / "muse-brain-heal.sh"
        self.assertEqual(backup.read_text(encoding="utf-8"), "# heal v1\n")
        mode = stat.S_IMODE((self.dest / "muse-brain-heal.sh").stat().st_mode)
        self.assertEqual(mode, 0o700)

    def test_broken_source_leaves_dest_untouched(self) -> None:
        script_sync.sync_scripts(self.src, self.dest, self.state)
        before = {p.name: script_sync._sha256(p)
                  for p in self.dest.iterdir()}
        missing = script_sync.sync_scripts(
            self.src / "nope", self.dest, self.state)
        self.assertTrue(missing["errors"])
        self.assertEqual(missing["synced"], [])
        _write(self.src / "muse-brain-heal.sh", "")
        empty = script_sync.sync_scripts(self.src, self.dest, self.state)
        self.assertTrue(empty["errors"])
        self.assertEqual(empty["synced"], [])
        after = {p.name: script_sync._sha256(p) for p in self.dest.iterdir()}
        self.assertEqual(before, after)


class RegistrationCheckTest(unittest.TestCase):
    def _repo(self, root: Path, poll: int = 300,
              register: bool = True) -> Path:
        _write(root / "config" / "hooks.yaml", f"""\
hooks:
  - id: muse-brain-heal
    poll_sec: 300
    script: muse-brain-heal.sh
  - id: muse-brain-curator
    poll_sec: 900
    script: muse-brain-curator.sh
    execution: central
""")
        _write(root / "tools-dist" / "hooks" / "muse-brain-heal.sh", "# h\n")
        _write(root / "tools-dist" / "hooks" / "muse-brain-curator.sh",
               "# c\n")
        reg = {"hooks": [
            {"id": "muse-brain-heal", "register": register,
             "poll_interval_secs": poll, "script": "muse-brain-heal.sh"},
            {"id": "muse-brain-curator", "register": False,
             "poll_interval_secs": 900, "script": "muse-brain-curator.sh"},
        ]}
        _write(root / "tools-dist" / "hooks" / "registration.template.json",
               json.dumps(reg))
        return root

    def test_consistent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = script_sync.check_registration(self._repo(Path(tmp)))
        self.assertTrue(result["ok"], result)

    def test_poll_and_register_diffs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = script_sync.check_registration(
                self._repo(Path(tmp), poll=60, register=False))
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["diffs"]), 2)


if __name__ == "__main__":
    unittest.main()
