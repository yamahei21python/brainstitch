"""tools/scan_secrets.py の instance config 許可のテスト。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import scan_secrets  # noqa: E402

# 検出対象のダミーは平文で書かず組み立てる
ALLOWED = "agent@" + "example" + ".invalid"
OTHER = "someone@" + "gmail" + ".com"
DOMAIN = "@" + "example" + ".invalid"


REDACT_RULES = (
    "rules:\n"
    "  - type: email\n"
    '    pattern: "[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\\\.[A-Za-z]{2,}"\n'
)


def make_repo(root: Path, files: dict[str, str]) -> Path:
    files = {"tools/redact_rules.yaml": REDACT_RULES, **files}
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


class InstanceAllowlistTest(unittest.TestCase):
    def test_allowed_emails_from_instance_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp), {
                "memory/facts/a.md": f"claim: contact {ALLOWED}\n",
                "config/allowed-emails.txt": f"# comment\n{ALLOWED}\n",
            })
            errors = scan_secrets.scan_repo(repo)
            self.assertEqual(
                [e for e in errors if e.startswith("pii[email]")], [])

    def test_domain_allowance_and_other_email_still_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp), {
                "memory/facts/a.md": f"claim: {ALLOWED} and {OTHER}\n",
                "config/allowed-emails.txt": f"{DOMAIN}\n",
            })
            errors = scan_secrets.scan_repo(repo)
            self.assertEqual(
                len([e for e in errors if e.startswith("pii[email]")]), 1)

    def test_known_false_positives_from_instance_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp), {
                "config/scan-known-false-positives.txt":
                    "# comment\nhigh-entropy string in x.md: abc\n",
            })
            lines = scan_secrets._instance_lines(
                repo, "scan-known-false-positives.txt")
            self.assertEqual(lines, ["high-entropy string in x.md: abc"])



class RedactTest(unittest.TestCase):
    def test_allowed_email_kept_other_redacted(self):
        # scan 検査で許可されたメールは ingest redact でも保持する
        # （伏せると home と生成物が毎回食い違い core 差分が消えない）。
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_repo(Path(tmp), {})
            rules = scan_secrets.load_redact_rules(repo)
            out = scan_secrets.redact(
                f"{ALLOWED} and {OTHER}", rules, allowed=[ALLOWED])
            self.assertIn(ALLOWED, out)
            self.assertNotIn(OTHER, out)
            self.assertIn("[REDACTED:email]", out)

    def test_phone_pattern_ignores_date_filename(self):
        # 実ルール: 日付入りファイル名は電話番号ではない。
        repo = Path(__file__).resolve().parents[1]
        rules = dict(scan_secrets.load_redact_rules(repo))
        pat = rules["phone"]
        self.assertIsNone(pat.search("MEMORY-2027-01-01-2133.md"))
        dummy = "090" + "-1234" + "-5678"
        self.assertIsNotNone(pat.search(f"tel {dummy}"))


class PasswordAssignPlaceholderTest(unittest.TestCase):
    def test_redacted_placeholder_is_not_a_secret(self):
        # 例示の api_key=<redacted> は実値ではない（imozuru コメント由来）
        pat = dict(scan_secrets.TOKEN_PATTERNS)["password_assign"]
        self.assertIsNone(pat.search("api_key=<redacted>"))
        self.assertIsNone(pat.search('api_key="[REDACTED]"'))
        dummy = "api_key=" + "x" * 16
        self.assertIsNotNone(pat.search(dummy))

if __name__ == "__main__":
    unittest.main()
