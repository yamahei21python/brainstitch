"""connectors_manifest.py（#54）のテスト。"""
from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import connectors_manifest as cm  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _make_repo(root: Path) -> Path:
    _write(root / "connectors/custom.a/CONNECTOR.md", "# a\n")
    _write(root / "tools-dist/connectors/custom.a/bin/a.py", "print(1)\n")
    _write(root / "connectors/custom.b/CONNECTOR.md", "# b\n")
    _write(root / "tools-dist/connectors/custom.c/bin/c.py", "print(3)\n")
    return root


class TestConnectorsManifest(unittest.TestCase):
    def test_statuses_and_hashes(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_repo(Path(td))
            manifest = cm.build_manifest(root)
            by_name = {c["name"]: c for c in manifest["connectors"]}
            self.assertEqual(by_name["custom.a"]["status"], "both")
            self.assertEqual(by_name["custom.b"]["status"], "doc-only")
            self.assertEqual(by_name["custom.c"]["status"], "helper-only")
            self.assertEqual(manifest["summary"]["doc_only"], ["custom.b"])
            self.assertEqual(manifest["summary"]["helper_only"],
                             ["custom.c"])
            doc = by_name["custom.a"]["doc"]
            self.assertEqual(
                doc["sha256"],
                hashlib.sha256(b"# a\n").hexdigest())
            self.assertEqual(doc["bytes"], 4)
            self.assertEqual(len(by_name["custom.a"]["helpers"]), 1)

    def test_write_then_check_roundtrip_and_stale(self):
        with tempfile.TemporaryDirectory() as td:
            root = _make_repo(Path(td))
            self.assertEqual(cm.main(["--repo", str(root)]), 0)
            self.assertTrue((root / cm.MANIFEST_REL).is_file())
            self.assertEqual(
                cm.main(["--repo", str(root), "--check"]), 0)
            _write(root / "connectors/custom.b/CONNECTOR.md", "# b2\n")
            self.assertEqual(
                cm.main(["--repo", str(root), "--check"]), 1)

    def test_real_repo_manifest_up_to_date(self):
        self.assertEqual(cm.main(["--repo", str(REPO_ROOT), "--check"]), 0)
        summary = cm.build_manifest(REPO_ROOT)["summary"]
        self.assertEqual(summary["total"], 34)
        self.assertEqual(summary["both"], 31)
        self.assertEqual(len(summary["doc_only"]), 3)
        self.assertEqual(summary["helper_only"], [])
        self.assertEqual(summary["helper_files"], 41)


if __name__ == "__main__":
    unittest.main()
