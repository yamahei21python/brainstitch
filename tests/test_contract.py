"""Python 生成 desired（schema 2）と schema/Workers の契約テスト。"""
from __future__ import annotations

import json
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
    def test_schema_file_matches_generated_fields(self):
        schema = json.loads(
            (REPO_ROOT / "workers" / "schema" / "desired.schema.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schema"]["enum"], [1, 2])
        for key in ("agent", "commit", "hooks", "core_files", "scripts"):
            self.assertIn(key, schema["required"])
        # change_id は commit と同値の重複フィールドだったため廃止
        self.assertNotIn("change_id", schema["properties"])

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "instance"
            bootstrap.bootstrap(REPO_ROOT, target, init_git=True)
            state = desired_state.build_desired_state(target, "example-agent")
            self.assertEqual(state["schema"], 2)
            self.assertNotIn("change_id", state)
            client.validate_desired(state)
            self.assertTrue(state["core_files"])
            self.assertIn("enabled", state["core_files"][0])
            for key in state:
                self.assertIn(key, schema["properties"], key)

            # legacy schema 1 でも新形式 key なら受け入れる
            legacy_ok = {**state, "schema": 1}
            client.validate_desired(legacy_ok)

    def test_workers_have_no_desired_validation_or_kv(self):
        # desired は Workers に持たない（deploy clone のローカル生成が正本）。
        validate_js = (REPO_ROOT / "workers" / "src" / "validate.js").read_text()
        for gone in ("validateDesired", "checkConformance", "DESIRED_FIELDS"):
            self.assertNotIn(gone, validate_js)
        toml = (REPO_ROOT / "workers" / "wrangler.toml").read_text()
        self.assertNotIn("DESIRED_KV", toml)
        self.assertNotIn("kv_namespaces", toml)


if __name__ == "__main__":
    unittest.main()
