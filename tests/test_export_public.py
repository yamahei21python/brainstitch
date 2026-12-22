"""tools/export_public.py のテスト（unittest。pytest 不要）。

個人情報ダミーは実行時に組み立てる。このファイル自体が export 対象で
個人情報検査を受けるため、検出対象文字列を平文で書かない。
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import export_public  # noqa: E402

# 検出されるべきダミー（平文では書かず組み立てる）
DUMMY_NAME = chr(0x5C71) + chr(0x4E0B) + chr(0x822A) + chr(0x5E73)
DUMMY_LOGIN = "yama" + "hei" + "21"
DUMMY_EMAIL = "real.person@" + "gmail" + ".com"
DUMMY_REAL_DOMAIN = "someone@" + "muse" + ".ai"
DUMMY_HOME = "/" + "home" + "/" + "someuser" + "/notes.md"
DUMMY_LONG_ID = "12345" + "6789012"
DUMMY_LABELED_ID = "installation_id: " + "1234" + "5678"
DUMMY_PRIVATE_KEY = "-----BEGIN RSA PRIVATE" + " KEY-----"
DUMMY_PHONE = "090" + "-" + "1234" + "-" + "5678"
DUMMY_TAILNET_IP = "100." + "101." + "2." + "3"
DUMMY_PUBLIC_IP = "203." + "0." + "114." + "9"  # TEST-NET 外の公開帯ダミー
DUMMY_DOC_IP = "192.0.2.1"
DUMMY_ESCAPED_EMAIL = "someone@" + "gmail" + r"\.com"
DUMMY_SECRET_LITERAL = "api_" + "key = 'abcd1234efgh5678'"


def make_repo(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def run_export(repo: Path, out: Path, dry_run: bool = False) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = export_public.export(repo, out, dry_run=dry_run)
    return rc, buf.getvalue()


CLEAN_FILES = {
    "tools/ok.py": "# clean tool\nprint('ok')\n",
    "docs/ok.md": "# doc\n連絡先は taro@example.invalid（サンプル）\n",
    "templates/public-README.md": "# public readme\n",
    "fixtures/sample-instance/README.md": "# sample\n",
    # allowlist 外: 個人情報があっても対象にならず、出力もされない
    "memory/facts/private.md": f"claim: {DUMMY_NAME} {DUMMY_EMAIL}\n",
    "agents/example-agent/USER.md": f"Name: {DUMMY_NAME}\n",
    # 明示 exclude
    "tools/import_phase1.py": f"# {DUMMY_NAME}\n",
}


class ExportPublicTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.repo = make_repo(self.base / "repo", dict(CLEAN_FILES))
        self.out = self.base / "public"

    def tearDown(self):
        self._tmp.cleanup()

    def test_clean_export_only_allowlisted(self):
        rc, log = run_export(self.repo, self.out)
        self.assertEqual(rc, 0, log)
        exported = sorted(
            p.relative_to(self.out).as_posix()
            for p in self.out.rglob("*") if p.is_file())
        self.assertEqual(exported, [
            "README.md",  # templates/public-README.md の変換先
            "docs/ok.md",
            "fixtures/sample-instance/README.md",
            "tools/ok.py",
        ])

    def test_personal_dummy_sanitized_or_fails(self):
        """変換可能な個人情報は除去して出力、変換不能なものは fail。"""
        sanitized = {
            "real_name": DUMMY_NAME, "real_login": DUMMY_LOGIN,
            "email": DUMMY_EMAIL, "real_address_domain": DUMMY_REAL_DOMAIN,
            "home_path": DUMMY_HOME, "long_numeric_id": DUMMY_LONG_ID,
        }
        for label, dummy in sanitized.items():
            with self.subTest(dummy=label):
                repo = make_repo(self.base / f"repo-{label}", {
                    "tools/ok.py": "# ok\n",
                    "docs/leak.md": f"memo: {dummy}\n",
                })
                out = self.base / f"public-{label}"
                rc, log = run_export(repo, out)
                self.assertEqual(rc, 0, log)
                self.assertNotIn(dummy, (out / "docs/leak.md").read_text())
        for label, dummy in {"labeled_id": DUMMY_LABELED_ID,
                             "private_key": DUMMY_PRIVATE_KEY,
                             "phone": DUMMY_PHONE}.items():
            with self.subTest(dummy=label):
                repo = make_repo(self.base / f"repo-{label}", {
                    "tools/ok.py": "# ok\n",
                    "docs/leak.md": f"memo: {dummy}\n",
                })
                out = self.base / f"public-{label}"
                rc, log = run_export(repo, out)
                self.assertEqual(rc, 1, log)
                self.assertFalse(out.exists())
                self.assertNotIn(dummy, log)

    def test_personal_name_in_path_fails(self):
        repo = make_repo(self.base / "repo-path", {
            f"docs/{DUMMY_LOGIN}.md": "# clean body\n",
        })
        out = self.base / "public-path"
        rc, log = run_export(repo, out)
        self.assertEqual(rc, 1, log)
        self.assertFalse(out.exists())

    def test_dry_run_writes_nothing(self):
        rc, log = run_export(self.repo, self.out, dry_run=True)
        self.assertEqual(rc, 0, log)
        self.assertIn("dry-run", log)
        self.assertFalse(self.out.exists())

    def test_dry_run_dirty_fails(self):
        repo = make_repo(self.base / "repo-dirty", {
            "docs/leak.md": f"memo: {DUMMY_PHONE}\n",
        })
        rc, log = run_export(repo, self.base / "public-dirty", dry_run=True)
        self.assertEqual(rc, 1, log)
        self.assertFalse((self.base / "public-dirty").exists())

    def test_example_placeholders_pass(self):
        findings = export_public.scan_text(
            "docs/ok.md",
            "a@example.com b@example.org c@example.invalid "
            "path: /home/<username>/x login: example-user\n")
        self.assertEqual(findings, [])


    def test_ip_and_escaped_email_fail(self):
        for label, dummy in {"tailnet_ip": DUMMY_TAILNET_IP,
                             "ipv4_public": DUMMY_PUBLIC_IP,
                             "escaped_email": DUMMY_ESCAPED_EMAIL}.items():
            with self.subTest(dummy=label):
                repo = make_repo(self.base / f"repo-{label}", {
                    "docs/leak.md": f"memo: {dummy}\n",
                })
                out = self.base / f"public-{label}"
                rc, log = run_export(repo, out)
                self.assertEqual(rc, 1, log)
                self.assertFalse(out.exists())
                self.assertNotIn(dummy, log)

    def test_document_and_loopback_ips_pass(self):
        findings = export_public.scan_text(
            "docs/ok.md",
            f"doc {DUMMY_DOC_IP} loop 127.0.0.1 lan 192.168.1.1 "
            "ua Chrome/120.0.6099.109 meta 100.100.100.200\n")
        self.assertEqual(findings, [])

    def test_imozuru_mock_resolver_ip_allowlisted(self):
        # SSRF ガードのモック resolver 固定IPはファイル単位で免除するが、
        # 同じ IP でも他ファイルでは fail する
        for rel in ("skills/imozuru/scripts/access.py",
                    "skills/imozuru/scripts/scholar.py"):
            findings = export_public.scan_text(
                rel, f"resolver=lambda _h: ['{DUMMY_PUBLIC_IP}']\n")
            self.assertEqual(findings, [], rel)
        findings = export_public.scan_text(
            "skills/imozuru/scripts/other.py",
            f"resolver=lambda _h: ['{DUMMY_PUBLIC_IP}']\n")
        self.assertEqual([f.category for f in findings], ["ipv4_public"])

    def test_secret_in_third_party_prefix_fails(self):
        repo = make_repo(self.base / "repo-third-party", {
            "skills/last30days/leak.py": DUMMY_SECRET_LITERAL + "\n",
        })
        out = self.base / "public-third-party"
        rc, log = run_export(repo, out)
        self.assertEqual(rc, 1, log)
        self.assertFalse(out.exists())

    def test_image_metadata_fails(self):
        repo = self.base / "repo-image"
        (repo / "skills/imozuru/assets").mkdir(parents=True)
        # tEXt チャンク入り PNG（最小構成）
        import struct as _s
        def chunk(typ, data):
            return _s.pack(">I", len(data)) + typ + data + b"\x00\x00\x00\x00"
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\x00" * 13)
               + chunk(b"tEXt", b"Comment\x00hello") + chunk(b"IEND", b""))
        (repo / "skills/imozuru/assets/x.png").write_bytes(png)
        rc, log = run_export(repo, self.base / "public-image")
        self.assertEqual(rc, 1, log)
        self.assertIn("image_metadata", log)

    def test_nonempty_out_is_refused_and_preserved(self):
        self.out.mkdir(parents=True)
        keep = self.out / "keep.txt"
        keep.write_text("keep", encoding="utf-8")
        rc, log = run_export(self.repo, self.out)
        self.assertEqual(rc, 2, log)
        self.assertEqual(keep.read_text(encoding="utf-8"), "keep")

    def test_collect_excludes_and_non_allowlisted(self):
        collected = [p.as_posix() for p in export_public.collect(self.repo)]
        self.assertNotIn("tools/import_phase1.py", collected)
        self.assertNotIn("memory/facts/private.md", collected)
        self.assertNotIn("agents/example-agent/USER.md", collected)
        self.assertIn("tools/ok.py", collected)


if __name__ == "__main__":
    unittest.main()
