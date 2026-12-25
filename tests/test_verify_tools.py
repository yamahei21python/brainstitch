"""verify_tools（tools-registry 検証・status 集約）のテスト。"""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import verify_tools  # noqa: E402


def _write_repo(root: Path, tools: list[dict]) -> Path:
    (root / "tools-registry").mkdir(parents=True, exist_ok=True)
    (root / "tools-registry" / "registry.yaml").write_text(
        yaml.safe_dump({"version": 1, "tools": tools},
                       allow_unicode=True, sort_keys=False),
        encoding="utf-8")
    return root


class VerifyToolsTest(unittest.TestCase):
    def _base_tools(self, root: Path) -> list[dict]:
        present = root / "present.bin"
        present.write_text("x", encoding="utf-8")
        missing = root / "missing.bin"
        return [
            {"name": "ok-tool", "scope": "common", "status": "adopted",
             "version": "2.2.21", "presence": [str(present)],
             "verify_cmd": "true", "version_cmd": "echo 2.2.21"},
            {"name": "unpinned-ok", "scope": "common", "status": "adopted",
             "version": "unpinned", "presence": [str(present)],
             "verify_cmd": "true",
             "unpinned_reason": "上流の取得 commit 未記録"},
            {"name": "absent-tool", "scope": "agent-local", "status": "adopted",
             "version": "1.0.0", "presence": [str(missing)],
             "verify_cmd": "true"},
            {"name": "skip-tool", "scope": "undecided",
             "status": "not-adopted", "version": "unpinned",
             "verify_cmd": None, "review_by": "2099-01-01"},
        ]

    def test_states_and_json_output(self):
        with tempfile.TemporaryDirectory() as td:
            root = _write_repo(Path(td), self._base_tools(Path(td)))
            out = io.StringIO()
            with redirect_stdout(out):
                rc = verify_tools.main(["--repo", str(root), "--json",
                                        "--today", "2026-12-26"])
            self.assertEqual(rc, 0)
            doc = json.loads(out.getvalue())
            by_name = {r["name"]: r for r in doc["tools"]}
            self.assertEqual(by_name["ok-tool"]["state"], "version-ok")
            self.assertEqual(by_name["ok-tool"]["version"], "2.2.21")
            self.assertEqual(by_name["unpinned-ok"]["state"], "present")
            self.assertEqual(by_name["absent-tool"]["state"], "absent")
            self.assertEqual(by_name["skip-tool"]["state"], "skipped")
            self.assertEqual(doc["pin_issues"], [])
            self.assertEqual(doc["counts"]["version-ok"], 1)
            self.assertIsNone(doc["agent"])
            self.assertNotIn("generated_at", doc)

    def test_version_mismatch_is_exit_1(self):
        with tempfile.TemporaryDirectory() as td:
            tools = self._base_tools(Path(td))
            tools.append({
                "name": "drift-tool", "scope": "agent-local",
                "status": "adopted", "version": "9.9.9",
                "presence": [str(Path(td) / "present.bin")],
                "verify_cmd": "true", "version_cmd": "echo 1.0.0"})
            root = _write_repo(Path(td), tools)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = verify_tools.main(["--repo", str(root), "--json",
                                        "--today", "2026-12-26"])
            self.assertEqual(rc, 1)
            doc = json.loads(out.getvalue())
            row = next(r for r in doc["tools"] if r["name"] == "drift-tool")
            self.assertEqual(row["state"], "version-mismatch")

    def test_pin_policy_issues_and_strict(self):
        with tempfile.TemporaryDirectory() as td:
            present = Path(td) / "present.bin"
            present.write_text("x", encoding="utf-8")
            tools = [
                {"name": "common-no-reason", "scope": "common",
                 "status": "adopted", "version": "unpinned",
                 "presence": [str(present)], "verify_cmd": "true"},
                {"name": "undecided-no-date", "scope": "undecided",
                 "status": "not-adopted", "version": "unpinned",
                 "verify_cmd": None},
                {"name": "undecided-expired", "scope": "undecided",
                 "status": "not-adopted", "version": "unpinned",
                 "verify_cmd": None, "review_by": "2026-01-01"},
                {"name": "undecided-future", "scope": "undecided",
                 "status": "not-adopted", "version": "unpinned",
                 "verify_cmd": None, "review_by": "2099-01-01"},
            ]
            root = _write_repo(Path(td), tools)
            out = io.StringIO()
            with redirect_stdout(out):
                rc = verify_tools.main(["--repo", str(root),
                                        "--today", "2026-12-26"])
            self.assertEqual(rc, 0)  # 既定は報告のみ
            self.assertIn("PIN common-no-reason: unpinned-reason-missing",
                          out.getvalue())
            self.assertIn("PIN undecided-no-date: undecided-deadline-missing",
                          out.getvalue())
            self.assertIn("PIN undecided-expired: undecided-expired",
                          out.getvalue())
            self.assertNotIn("PIN undecided-future", out.getvalue())
            with redirect_stdout(io.StringIO()):
                rc = verify_tools.main(["--repo", str(root), "--json",
                                        "--strict-pins",
                                        "--today", "2026-12-26"])
            self.assertEqual(rc, 1)
            # 期限前なら expired は出ない
            out2 = io.StringIO()
            with redirect_stdout(out2):
                rc = verify_tools.main(["--repo", str(root), "--json",
                                        "--today", "2025-12-26"])
            doc = json.loads(out2.getvalue())
            kinds = {i["kind"] for i in doc["pin_issues"]}
            self.assertNotIn("undecided-expired", kinds)
            self.assertEqual(rc, 0)

    def test_write_status_and_compare_detects_version_diff(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for agent, ver in (("A", "2.2.21"), ("B", "2.2.21"),
                               ("C", "2.3.0")):
                sub = root / agent
                present = sub / "present.bin"
                present.parent.mkdir(parents=True, exist_ok=True)
                present.write_text("x", encoding="utf-8")
                _write_repo(sub, [{
                    "name": "ctx", "scope": "common", "status": "adopted",
                    "version": "2.2.21", "presence": [str(present)],
                    "verify_cmd": "true",
                    "version_cmd": f"echo {ver}"}])
            status_files = []
            for agent in ("A", "B", "C"):
                status = root / f"status-{agent}.json"
                with redirect_stdout(io.StringIO()):
                    verify_tools.main([
                        "--repo", str(root / agent), "--agent", agent,
                        "--write-status", str(status)])
                self.assertEqual(
                    stat.S_IMODE(status.stat().st_mode), 0o600)
                doc = json.loads(status.read_text(encoding="utf-8"))
                self.assertEqual(doc["agent"], agent)
                self.assertEqual(doc["schema"], 1)
                self.assertRegex(doc["generated_at"],
                                 r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
                status_files.append(status)
            # A と B は同一版 → 不一致なし
            out = io.StringIO()
            with redirect_stdout(out):
                rc = verify_tools.main(["--compare", str(status_files[0]),
                                        str(status_files[1])])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["mismatches"], [])
            # C を加えると版不一致を検出（exit 1）
            out = io.StringIO()
            with redirect_stdout(out):
                rc = verify_tools.main(["--compare",
                                        *[str(p) for p in status_files]])
            self.assertEqual(rc, 1)
            result = json.loads(out.getvalue())
            self.assertEqual(result["agents"], ["A", "B", "C"])
            self.assertEqual([m["name"] for m in result["mismatches"]], ["ctx"])
            row = next(r for r in result["tools"] if r["name"] == "ctx")
            self.assertEqual(row["versions"], {"A": "2.2.21", "B": "2.2.21",
                                               "C": "2.3.0"})
            self.assertTrue(row["mismatch"])
            # 壊れた入力は exit 2
            bad = root / "bad.json"
            bad.write_text("{}", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                self.assertEqual(verify_tools.main(["--compare", str(bad)]), 2)


if __name__ == "__main__":
    unittest.main()
