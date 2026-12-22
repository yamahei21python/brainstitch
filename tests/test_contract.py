"""Python 生成 desired（schema 2）と Workers 検証の契約テスト。"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import bootstrap  # noqa: E402
import client  # noqa: E402
import desired_state  # noqa: E402


class DesiredContractTest(unittest.TestCase):
    def test_schema_file_and_cross_language_validation(self):
        schema = json.loads(
            (REPO_ROOT / "workers" / "schema" / "desired.schema.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schema"]["enum"], [1, 2])
        for key in ("agent", "commit", "hooks", "core_files", "scripts"):
            self.assertIn(key, schema["required"])

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "instance"
            bootstrap.bootstrap(REPO_ROOT, target, init_git=True)
            state = desired_state.build_desired_state(target, "example-agent")
            self.assertEqual(state["schema"], 2)
            client.validate_desired(state)
            self.assertTrue(state["core_files"])
            self.assertIn("enabled", state["core_files"][0])

            node = shutil.which("node")
            if node is None:
                self.skipTest("node not available")
            uri = (REPO_ROOT / "workers" / "src" / "validate.js").as_uri()
            script = (
                f"import {{ validateDesired }} from {json.dumps(uri)};\n"
                "let s = '';\n"
                "process.stdin.on('data', d => s += d).on('end', () => {\n"
                "  const p = validateDesired(JSON.parse(s));\n"
                "  if (p) { console.error(p); process.exit(1); }\n"
                "});\n"
            )
            proc = subprocess.run(
                [node, "--input-type=module", "-e", script],
                input=json.dumps(state), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

            # legacy schema 1 でも新形式 key なら受け入れる
            legacy_ok = {**state, "schema": 1}
            client.validate_desired(legacy_ok)
            proc = subprocess.run(
                [node, "--input-type=module", "-e", script],
                input=json.dumps(legacy_ok), capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
