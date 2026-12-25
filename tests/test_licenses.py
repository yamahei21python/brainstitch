"""ライセンス欄の検証（#64: NOTICE / skill.yaml / tools-dist/COMPONENTS.yaml）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import validate  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class LicenseErrorsTest(unittest.TestCase):
    def test_real_repo_has_licenses(self):
        self.assertEqual(validate.license_errors(REPO_ROOT), [])

    def test_skill_requires_skill_yaml_and_license(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "skills/a/SKILL.md", "# a\n")  # skill.yaml 無し
            _write(root / "skills/b/SKILL.md", "# b\n")
            _write(root / "skills/b/skill.yaml", "name: b\n")  # license 無し
            _write(root / "skills/c/SKILL.md", "# c\n")
            _write(root / "skills/c/skill.yaml",
                   "name: c\nlicense: Apache-2.0\n")
            errors = validate.license_errors(root)
            self.assertTrue(any("skills/a" in e and "skill.yaml が無い" in e
                                for e in errors), errors)
            self.assertTrue(any("skills/b" in e and "license 欄が無い" in e
                                for e in errors), errors)
            self.assertFalse(any("skills/c" in e for e in errors), errors)

    def test_non_apache_skill_requires_origin_and_notice(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # MIT + origin 無し + NOTICE 記載なし → 両方 error
            _write(root / "skills/ext/skill.yaml",
                   "name: ext\nlicense: MIT\n")
            _write(root / "NOTICE.md", "# NOTICE\n")
            errors = validate.license_errors(root)
            self.assertTrue(any("skills/ext" in e and "origin" in e
                                for e in errors), errors)
            self.assertTrue(any("NOTICE.md" in e
                                and "skills/ext/" in e
                                for e in errors), errors)
            # origin と NOTICE 記載が揃えば通る
            _write(root / "skills/ext/skill.yaml",
                   "name: ext\nlicense: MIT\n"
                   "origin: https://example.com/ext\n")
            _write(root / "NOTICE.md",
                   "# NOTICE\n| `skills/ext/` | ext | MIT |\n")
            self.assertEqual(validate.license_errors(root), [])
            # NOTICE.md 自体が無い場合も error
            (root / "NOTICE.md").unlink()
            errors = validate.license_errors(root)
            self.assertTrue(any("NOTICE.md が無い" in e
                                for e in errors), errors)

    def test_apache_skill_needs_no_origin_or_notice(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "skills/own/skill.yaml",
                   "name: own\nlicense: Apache-2.0\n")
            self.assertEqual(validate.license_errors(root), [])

    def test_tools_dist_requires_manifest_coverage_and_license(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write(root / "tools-dist/foo/x.py", "x = 1\n")
            errors = validate.license_errors(root)
            self.assertTrue(any("COMPONENTS.yaml が無い" in e
                                for e in errors), errors)
            _write(root / "tools-dist/COMPONENTS.yaml",
                   "version: 1\ncomponents:\n"
                   "  - path: foo\n    license: Apache-2.0\n")
            self.assertEqual(validate.license_errors(root), [])
            # license 欄なし
            _write(root / "tools-dist/COMPONENTS.yaml",
                   "version: 1\ncomponents:\n  - path: foo\n")
            errors = validate.license_errors(root)
            self.assertTrue(any("foo の license 欄が無い" in e
                                for e in errors), errors)
            # 未記載コンポーネント
            _write(root / "tools-dist/COMPONENTS.yaml",
                   "version: 1\ncomponents: []\n")
            errors = validate.license_errors(root)
            self.assertTrue(any("tools-dist/foo: COMPONENTS.yaml に記載が無い"
                                in e for e in errors), errors)
            # 実在しない path
            _write(root / "tools-dist/COMPONENTS.yaml",
                   "version: 1\ncomponents:\n"
                   "  - path: foo\n    license: Apache-2.0\n"
                   "  - path: ghost\n    license: MIT\n")
            errors = validate.license_errors(root)
            self.assertTrue(any("ghost が実在しない" in e
                                for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
