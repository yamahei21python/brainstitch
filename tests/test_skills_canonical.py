"""check_skill_duplicates.py（#53）のテスト。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import check_skill_duplicates as csd  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestSkillsCanonical(unittest.TestCase):
    def test_undeclared_duplicate_detected_empty_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "skills/a/SKILL.md", "same\n")
            _write(root / "tools-dist/a/SKILL.md", "same\n")
            _write(root / "skills/a/.write-lock", "")
            _write(root / "tools-dist/a/empty.py", "")
            result = csd.check(root)
            self.assertEqual(len(result["undeclared_duplicate_groups"]), 1)
            self.assertEqual(result["tools_dist_skills"], ["a"])

    def test_declared_pair_drift_and_regenerate(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            canonical, generated = csd.DECLARED_PAIRS[0]
            _write(root / canonical, "v2\n")
            _write(root / generated, "v1\n")
            result = csd.check(root)
            self.assertEqual(result["declared_pairs"][0]["status"],
                             "drift")
            self.assertEqual(result["undeclared_duplicate_groups"], [])
            written = csd.write_generated(root)
            self.assertEqual(written, [generated])
            self.assertEqual((root / generated).read_text(), "v2\n")
            self.assertEqual(csd.write_generated(root), [])  # 冪等

    def test_managed_mismatch_reported_not_authorized(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "config/brain.yaml",
                   "managed_skills: [a]\n")
            _write(root / "skills/a/skill.yaml",
                   "name: a\nskill_improvement: {managed: true}\n")
            _write(root / "skills/b/skill.yaml",
                   "name: b\nskill_improvement: {managed: true}\n")
            _write(root / "skills/c/skill.yaml",
                   "name: c\nmanaged: false\n")
            report = csd.managed_report(root)
            self.assertEqual(report["only_in_skill_yaml"], ["b"])
            self.assertEqual(report["only_in_brain"], [])
            self.assertEqual(report["skill_yaml_managed_false"], ["c"])

    def test_real_repo_measured_state(self):
        result = csd.check(REPO_ROOT)
        self.assertEqual(result["skills_count"], 25)
        self.assertEqual(result["skills_missing_skill_md"], [])
        self.assertEqual(result["skills_missing_skill_yaml"], [])
        self.assertEqual(result["tools_dist_skills"], [])
        self.assertEqual(result["undeclared_duplicate_groups"], [])
        self.assertEqual(result["declared_pairs"][0]["status"],
                         "identical")
        # public には config/brain.yaml（instance 側）が無いため認可リストは空。
        # skill.yaml 側の managed: true 表明がそのまま差分として報告される。
        self.assertEqual(result["managed"]["only_in_skill_yaml"], [
            "agent_liaison_email", "ambiguous_question_disambiguation",
            "claim_source_verification", "delegated_acceptance_verification",
            "free_tier_quota_budgeting", "live_status_verification",
            "local_transit_in_trip", "paste_ready_agent_handoff",
            "resumable_save_design", "timetable_first_local_transit"])
        self.assertEqual(result["managed"]["only_in_brain"], [])
        self.assertEqual(csd.main(["--repo", str(REPO_ROOT)]), 0)
        self.assertEqual(
            csd.main(["--repo", str(REPO_ROOT), "--strict-managed"]), 1)


if __name__ == "__main__":
    unittest.main()
