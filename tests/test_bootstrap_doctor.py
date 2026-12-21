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


class BootstrapDoctorTest(unittest.TestCase):
    def test_bootstrap_then_doctor_clean(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "instance"
            result = bootstrap.bootstrap(REPO_ROOT, target)
            self.assertTrue((target / "tools" / "validate.py").is_file())
            self.assertTrue((target / "config" / "brain.yaml").is_file())
            self.assertTrue((target / "config" / "hosts.yaml").is_file())
            self.assertGreater(result["files"], 0)
            diag = doctor.diagnose(target)
            errors = [r for r in diag["rows"] if r["level"] == "error"]
            self.assertEqual(errors, [], diag)
            self.assertTrue(diag["ok"])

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

    def test_audit_direct_flags_manual_commit(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name",
                            "tester"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email",
                            "tester@example.invalid"], check=True)
            (repo / "a.txt").write_text("a\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"],
                           check=True)
            result = gate.audit_direct(repo, count=5)
            self.assertTrue(result["ok"], result)  # 初期コミットは対象外
            (repo / "b.txt").write_text("b\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-qm",
                            "direct change"], check=True)
            result = gate.audit_direct(repo, count=5)
            self.assertFalse(result["ok"])
            self.assertTrue(result["direct_candidates"])


if __name__ == "__main__":
    unittest.main()
