"""gate.audit_direct のテスト（#134 squash merge 誤検知）。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import gate  # noqa: E402


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


class AuditDirectTest(unittest.TestCase):
    def _repo_with_commits(self, subjects):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        _git(repo, "init", "-q")
        _git(repo, "config", "user.email", "t@example.com")
        _git(repo, "config", "user.name", "Tester")
        (repo / "config").mkdir()
        (repo / "config" / "brain.yaml").write_text(
            "human_login: tester\n", encoding="utf-8")
        for i, subject in enumerate(subjects):
            (repo / f"f{i}.txt").write_text(str(i), encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", subject)
        return repo

    def test_squash_merge_not_flagged(self):
        repo = self._repo_with_commits(
            ["init", "feat: x (#12)", "fix: y (#13)"])
        result = gate.audit_direct(repo, count=20)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["direct_candidates"], [])

    def test_direct_commit_flagged(self):
        repo = self._repo_with_commits(["init", "feat: direct"])
        result = gate.audit_direct(repo, count=20)
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["direct_candidates"]), 1)
        self.assertEqual(result["direct_candidates"][0]["subject"],
                         "feat: direct")

    def test_pr_ref_not_at_end_flagged(self):
        repo = self._repo_with_commits(["init", "see (#12) for details"])
        result = gate.audit_direct(repo, count=20)
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
