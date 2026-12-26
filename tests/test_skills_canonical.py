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

    def test_retired_managed_excluded_and_brain_leftover_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "config/brain.yaml",
                   "managed_skills: [a, old]\n")
            _write(root / "skills/a/skill.yaml",
                   "name: a\nskill_improvement: {managed: true, status: active}\n")
            _write(root / "skills/old/skill.yaml",
                   "name: old\nskill_improvement: {managed: true, status: retired}\n")
            report = csd.managed_report(root)
            self.assertEqual(report["skill_yaml_managed_true"], ["a"])
            self.assertEqual(report["skill_yaml_retired_managed_true"], ["old"])
            self.assertEqual(report["only_in_skill_yaml"], [])
            self.assertEqual(report["only_in_brain"], ["old"])

    def test_identical_skill_licenses_allowed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "skills/a/LICENSE", "MIT\n")
            _write(root / "skills/b/LICENSE", "MIT\n")
            _write(root / "skills/a/SKILL.md", "x\n")
            _write(root / "skills/b/SKILL.md", "y\n")
            result = csd.check(root)
            self.assertEqual(result["undeclared_duplicate_groups"], [])

    def test_validate_strict_managed_only_with_brain_yaml(self):
        sys.path.insert(0, str(REPO_ROOT / "tools"))
        import validate as validate_mod
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "ownership.yaml", "writers: {}\n")
            _write(root / "skills/b/skill.yaml",
                   "name: b\nskill_improvement: {managed: true, status: active}\n")
            # brain.yaml 無し（公開repo相当）は strict 対象外
            res = validate_mod.validate_repo(root, repo_only=True)
            self.assertFalse(any("managed_skills" in e for e in res.errors),
                             res.errors)
            _write(root / "config/brain.yaml", "managed_skills: []\n")
            res = validate_mod.validate_repo(root, repo_only=True)
            self.assertTrue(any("managed_skills 未登録" in e and "b" in e
                                for e in res.errors), res.errors)

    def test_real_repo_measured_state(self):
        result = csd.check(REPO_ROOT)
        # 固定値ではなく実測との整合を検証する（instance では
        # instance 固有 skill が増えるため件数は変わる）。
        actual = {d.name for d in (REPO_ROOT / "skills").iterdir()
                  if d.is_dir()}
        self.assertEqual(result["skills_count"], len(actual))
        self.assertEqual(result["skills_missing_skill_md"], [])
        self.assertEqual(result["skills_missing_skill_yaml"], [])
        self.assertEqual(result["declared_pairs"][0]["status"],
                         "identical")
        self.assertEqual(result["managed"]["only_in_brain"], [])
        # private instance 判定: config/brain.yaml（認可リスト正本）の有無
        is_instance = (REPO_ROOT / "config" / "brain.yaml").is_file()
        if not is_instance:
            # 公開repoの実測固定値（回帰検出用）
            self.assertEqual(result["skills_count"], 27)
            self.assertEqual(result["tools_dist_skills"], [])
            self.assertEqual(result["undeclared_duplicate_groups"], [])
            # config/brain.yaml が無いため認可リストは空。skill.yaml 側の
            # managed: true 表明がそのまま差分として報告される。
            self.assertEqual(result["managed"]["only_in_skill_yaml"], [
                "agent_liaison_email", "ambiguous_question_disambiguation",
                "claim_source_verification",
                "delegated_acceptance_verification",
                "free_tier_quota_budgeting", "live_status_verification",
                "local_transit_in_trip", "paste_ready_agent_handoff",
                "peer_agent_channel_coverage", "resumable_save_design"])
            self.assertEqual(
                result["managed"]["skill_yaml_retired_managed_true"],
                ["timetable_first_local_transit"])
            self.assertEqual(csd.main(["--repo", str(REPO_ROOT)]), 0)
            self.assertEqual(
                csd.main(["--repo", str(REPO_ROOT), "--strict-managed"]), 1)
        else:
            # instance: 認可リストは brain.yaml が正本。skill.yaml 表明が
            # 認可を超える分は報告のみ（勝手に認可を広げない）。
            # strict 化済み: 認可リストと skill.yaml 表明（retired 除く）は一致
            self.assertEqual(result["managed"]["only_in_skill_yaml"], [])
            self.assertEqual(result["managed"]["only_in_brain"], [])
            # 未宣言重複は削除候補 tools-dist/last30days との複製のみ許容。
            # skills/*/LICENSE 同士は check 側で許容済み。
            for group in result["undeclared_duplicate_groups"]:
                self.assertTrue(
                    all(path.startswith("skills/")
                        or path.startswith("tools-dist/last30days/")
                        for path in group), group)

if __name__ == "__main__":
    unittest.main()
