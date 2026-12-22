"""bootstrap / doctor / gate のテスト。"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import bootstrap  # noqa: E402
import doctor  # noqa: E402
import gate  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True)


class BootstrapDoctorTest(unittest.TestCase):
    def test_bootstrap_then_doctor_clean(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "instance"
            result = bootstrap.bootstrap(REPO_ROOT, target)
            self.assertTrue((target / "tools" / "validate.py").is_file())
            self.assertTrue((target / "config" / "brain.yaml").is_file())
            self.assertTrue((target / "config" / "hosts.yaml").is_file())
            self.assertGreater(result["files"], 0)
            # 旧サンプルfact（削除候補）は新規instanceへ伝播させない
            self.assertEqual(
                list(target.rglob("sample-fact-*.md")), [])
            diag = doctor.diagnose(target)
            errors = [r for r in diag["rows"] if r["level"] == "error"]
            self.assertEqual(errors, [], diag)
            self.assertTrue(diag["ok"])

    def test_doctor_detects_bad_hook_syntax(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "instance"
            bootstrap.bootstrap(REPO_ROOT, target)
            hook = target / "tools-dist" / "hooks" / "muse-brain-heal.sh"
            hook.write_text("if then fi\n", encoding="utf-8")
            diag = doctor.diagnose(target)
            names = [r["name"] for r in diag["rows"]
                     if r["level"] == "error"]
            self.assertIn("hook syntax", names)

    def test_bootstrap_refuses_nonempty_target(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "instance"
            target.mkdir()
            (target / "keep.txt").write_text("x", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                bootstrap.bootstrap(REPO_ROOT, target)
            self.assertTrue((target / "keep.txt").is_file())


class GateTest(unittest.TestCase):
    CHECKS = [{"name": "validate", "conclusion": "success"}]

    def test_unprotected_path_needs_only_validate(self):
        r = gate.evaluate_merge(["README.md"], [], "sha1", self.CHECKS)
        self.assertTrue(r["mergeable"])
        self.assertEqual(r["protected_paths"], [])

    def test_protected_path_requires_human_approval(self):
        r = gate.evaluate_merge(["tools/x.py"], [], "sha1", self.CHECKS,
                                human_login="example-user")
        self.assertFalse(r["mergeable"])
        review = [{"state": "APPROVED", "user": {"login": "example-user"},
                   "commit_id": "sha1"}]
        r = gate.evaluate_merge(["tools/x.py"], review, "sha1", self.CHECKS,
                                human_login="example-user")
        self.assertTrue(r["mergeable"])
        stale = [{**review[0], "commit_id": "old"}]
        r = gate.evaluate_merge(["tools/x.py"], stale, "sha1", self.CHECKS,
                                human_login="example-user")
        self.assertFalse(r["mergeable"])

    def test_missing_or_failed_validate_blocks(self):
        r = gate.evaluate_merge(["README.md"], [], "sha1", [])
        self.assertFalse(r["mergeable"])
        r = gate.evaluate_merge(
            ["README.md"], [], "sha1",
            [{"name": "validate", "conclusion": "failure"}])
        self.assertFalse(r["mergeable"])

    def test_audit_direct_skips_repo_without_human_login(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _git(repo, "init", "-q")
            result = gate.audit_direct(repo, count=5)
            self.assertTrue(result["ok"], result)
            self.assertIn("skipped", result)

    def test_audit_direct_flags_manual_commit(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            _git(repo, "init", "-q")
            _git(repo, "config", "user.name", "tester")
            _git(repo, "config", "user.email", "tester@example.invalid")
            (repo / "config").mkdir()
            (repo / "config" / "brain.yaml").write_text(
                "human_login: tester\n", encoding="utf-8")
            (repo / "a.txt").write_text("a\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "init")
            result = gate.audit_direct(repo, count=5)
            self.assertTrue(result["ok"], result)  # 初期コミットは対象外
            (repo / "b.txt").write_text("b\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "direct change")
            result = gate.audit_direct(repo, count=5)
            self.assertFalse(result["ok"])
            self.assertTrue(result["direct_candidates"])


if __name__ == "__main__":
    unittest.main()
