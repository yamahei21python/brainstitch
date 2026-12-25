"""tools/import_code.py のテスト（unittest。pytest 不要）。"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import import_code  # noqa: E402


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True)


def make_repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "config", "user.name", "test")
    git(root, "config", "user.email", "test@example.invalid")
    git(root, "add", "-A")
    # 巻き戻し警告（commit 時刻比較）のテストを時刻依存にしないため固定
    env = {**os.environ,
           "GIT_AUTHOR_DATE": "2020-01-01T00:00:00Z",
           "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "init"],
                   check=True, capture_output=True, env=env)
    return root


SOURCE_FILES = {
    "tools/tool.py": "# v2\n",
    "tools/new_tool.py": "# new\n",
    "docs/guide.md": "# guide\n",
    "ownership.yaml": "designated: example-agent\n",
    "config/modes.yaml": "agents: [example-agent]\n",
    "AGENTS.md": "# public agents\n",
    ".github/workflows/curator.yml": "on: schedule\n",
    "memory/facts/sample.md": "sample\n",
}

TARGET_FILES = {
    "tools/tool.py": "# v1 instance\n",
    "tools/instance_only.py": "# instance only\n",
    "ownership.yaml": "designated: real-agent\n",
    "config/modes.yaml": "agents: [real-agent]\n",
    "AGENTS.md": "# instance agents\n",
    "memory/facts/real.md": "real data\n",
    "agents/real-agent/USER.md": "real user\n",
}


class ImportCodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.source = make_repo(base / "public", SOURCE_FILES)
        self.target = make_repo(base / "instance", TARGET_FILES)

    def tearDown(self):
        self.tmp.cleanup()

    def test_code_path_classification(self):
        self.assertTrue(import_code.is_code_path("tools/tool.py"))
        self.assertTrue(import_code.is_code_path("skills/x/SKILL.md"))
        self.assertFalse(import_code.is_code_path("memory/facts/a.md"))
        self.assertFalse(import_code.is_code_path("agents/a/USER.md"))
        self.assertFalse(import_code.is_code_path("ownership.yaml"))
        self.assertFalse(import_code.is_code_path("config/modes.yaml"))
        self.assertFalse(import_code.is_code_path("AGENTS.md"))
        self.assertFalse(import_code.is_code_path("tools-registry/registry.yaml"))
        self.assertFalse(import_code.is_code_path("tools/import_phase1.py"))
        self.assertFalse(
            import_code.is_code_path(".github/workflows/curator.yml"))
        self.assertTrue(import_code.is_code_path(
            ".github/workflows/curator.yml", include_workflows=True))

    def test_import_updates_code_and_preserves_data(self):
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["added"],
                         ["docs/guide.md", "tools/new_tool.py"])
        self.assertEqual(planned["updated"], ["tools/tool.py"])
        self.assertEqual(planned["instance_only"], ["tools/instance_only.py"])
        self.assertEqual(planned["conflicts"], [])

        manifest = import_code.apply(
            self.source, self.target, planned, source_label="public")
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# v2\n")
        # 実データと instance 値は無傷
        self.assertEqual(
            (self.target / "memory/facts/real.md").read_text(), "real data\n")
        self.assertEqual(
            (self.target / "agents/real-agent/USER.md").read_text(),
            "real user\n")
        self.assertIn("real-agent",
                      (self.target / "ownership.yaml").read_text())
        self.assertIn("real-agent",
                      (self.target / "config/modes.yaml").read_text())
        self.assertEqual(
            (self.target / "AGENTS.md").read_text(), "# instance agents\n")
        # workflow は既定で取り込まない
        self.assertFalse(
            (self.target / ".github/workflows/curator.yml").exists())
        # manifest に pin と hash が記録される
        saved = json.loads(
            (self.target / import_code.MANIFEST_REL).read_text())
        self.assertEqual(saved["commit"], manifest["commit"])
        self.assertEqual(set(saved["files"]),
                         {"tools/tool.py", "tools/new_tool.py",
                          "docs/guide.md"})

    def test_check_detects_local_modification(self):
        planned = import_code.plan(self.source, self.target)
        import_code.apply(self.source, self.target, planned, "public")
        self.assertTrue(import_code.check(self.target)["ok"])
        (self.target / "tools/tool.py").write_text("# local hack\n")
        result = import_code.check(self.target)
        self.assertFalse(result["ok"])
        self.assertEqual(result["modified"], ["tools/tool.py"])

    def test_dirty_target_conflict(self):
        (self.target / "tools/tool.py").write_text("# uncommitted\n")
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["conflicts"], ["tools/tool.py"])
        rc = import_code.main([
            "--source", str(self.source), "--target", str(self.target)])
        self.assertEqual(rc, 1)
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# uncommitted\n")

    def write_excludes(self, text: str) -> None:
        path = self.target / import_code.EXCLUDES_FILE_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_exclude_file_loaded_by_default(self):
        # コメント・空行は無視され、glob 一致パスは対象から外れる
        self.write_excludes("# 先行改変した tool\n\ntools/tool.py\n")
        self.assertEqual(import_code.load_exclude_file(self.target),
                         ("tools/tool.py",))
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["excluded"], ["tools/tool.py"])
        self.assertNotIn("tools/tool.py", planned["selected"])
        self.assertEqual(planned["updated"], [])
        import_code.apply(self.source, self.target, planned, "public")
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# v1 instance\n")
        # 除外リスト自体は上書きされない
        self.assertIn("tools/tool.py",
                      (self.target / import_code.EXCLUDES_FILE_REL).read_text())

    def test_exclude_file_combines_with_cli_exclude(self):
        self.write_excludes("docs/**\n")
        planned = import_code.plan(
            self.source, self.target, excludes=("tools/new_tool.py",))
        self.assertEqual(planned["excluded"],
                         ["docs/guide.md", "tools/new_tool.py"])
        self.assertEqual(planned["selected"], ["tools/tool.py"])

    def test_ignore_exclude_file(self):
        self.write_excludes("tools/tool.py\n")
        planned = import_code.plan(
            self.source, self.target, use_exclude_file=False)
        self.assertEqual(planned["excluded"], [])
        self.assertEqual(planned["updated"], ["tools/tool.py"])

    def make_instance_newer(self) -> None:
        """instance 側 tools/tool.py の最終 commit を source より新しくする。"""
        (self.target / "tools/tool.py").write_text("# v1.1 instance newer\n")
        git(self.target, "add", "tools/tool.py")
        env = {**os.environ,
               "GIT_AUTHOR_DATE": "2099-01-01T00:00:00Z",
               "GIT_COMMITTER_DATE": "2099-01-01T00:00:00Z"}
        subprocess.run(
            ["git", "-C", str(self.target), "commit", "-qm", "local newer"],
            check=True, capture_output=True, env=env)

    def test_newer_instance_file_warns(self):
        self.make_instance_newer()
        planned = import_code.plan(self.source, self.target)
        self.assertEqual([w["path"] for w in planned["warnings"]],
                         ["tools/tool.py"])
        # dry-run でも警告が出て、既定では止まらない
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = import_code.main([
                "--source", str(self.source), "--target", str(self.target),
                "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertIn("警告", err.getvalue())
        self.assertIn("tools/tool.py", err.getvalue())

    def test_strict_aborts_on_newer_instance_file(self):
        self.make_instance_newer()
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = import_code.main([
                "--source", str(self.source), "--target", str(self.target),
                "--strict"])
        self.assertEqual(rc, 1)
        self.assertIn("警告", err.getvalue())
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(),
            "# v1.1 instance newer\n")

    def _commit_target_old(self, rel: str, text: str) -> None:
        """instance 側を source より新しい時刻にせず commit する。"""
        path = self.target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        git(self.target, "add", rel)
        env = {**os.environ,
               "GIT_AUTHOR_DATE": "2019-01-01T00:00:00Z",
               "GIT_COMMITTER_DATE": "2019-01-01T00:00:00Z"}
        subprocess.run(
            ["git", "-C", str(self.target), "commit", "-qm", "local old"],
            check=True, capture_output=True, env=env)

    def test_manifest_mismatch_warns_even_when_not_newer(self):
        # 実 import で manifest を作り、pin だけ進めた状態を模す:
        # 実ツリーが manifest と食い違うが時刻は source より旧い。
        planned = import_code.plan(self.source, self.target)
        import_code.apply(self.source, self.target, planned, "public")
        self._commit_target_old("tools/tool.py", "# diverged\n")
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["updated"], ["tools/tool.py"])
        self.assertEqual(
            [(w["path"], w["reasons"]) for w in planned["warnings"]],
            [("tools/tool.py", ["manifest-mismatch"])])
        # --strict dry-run でも警告で止まる（警告0で通過しない）
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            rc = import_code.main([
                "--source", str(self.source), "--target", str(self.target),
                "--dry-run", "--strict"])
        self.assertEqual(rc, 1)
        self.assertIn("manifest-mismatch", err.getvalue())
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# diverged\n")

    def test_manifest_missing_warns(self):
        planned = import_code.plan(self.source, self.target)
        import_code.apply(self.source, self.target, planned, "public")
        # manifest に無いコードパスが instance に先行存在し上書き対象になる
        (self.source / "tools/extra.py").write_text("# source\n")
        git(self.source, "add", "tools/extra.py")
        git(self.source, "commit", "-qm", "add extra")
        self._commit_target_old("tools/extra.py", "# instance\n")
        planned = import_code.plan(self.source, self.target)
        self.assertIn("tools/extra.py", planned["updated"])
        reasons = {w["path"]: w["reasons"] for w in planned["warnings"]}
        self.assertEqual(reasons.get("tools/extra.py"),
                         ["manifest-missing"])

    def test_no_warning_when_instance_not_newer(self):
        planned = import_code.plan(self.source, self.target)
        self.assertEqual(planned["warnings"], [])

    def test_uncommitted_source_change_not_imported(self):
        (self.source / "tools/tool.py").write_text("# uncommitted v3\n")
        planned = import_code.plan(self.source, self.target)
        import_code.apply(self.source, self.target, planned, "public")
        self.assertEqual(
            (self.target / "tools/tool.py").read_text(), "# v2\n")

    def test_apply_writes_atomic_and_manifest_last(self):
        planned = import_code.plan(self.source, self.target)
        calls = []
        real = import_code.atomic_write

        def spy(path, data, mode=None):
            calls.append((Path(path), mode))
            return real(path, data, mode=mode)

        with mock.patch.object(import_code, "atomic_write", spy):
            import_code.apply(self.source, self.target, planned, "public")
        self.assertEqual(len(calls), len(planned["selected"]) + 1)
        self.assertEqual(calls[-1][0],
                         self.target / import_code.MANIFEST_REL)
        self.assertIn((self.target / "tools/tool.py", 0o644), calls)
        self.assertTrue(import_code.check(self.target)["ok"])
        self.assertEqual(list(self.target.rglob("*.tmp*")), [])

    def test_apply_manifest_failure_keeps_old_manifest_and_check_detects(self):
        planned = import_code.plan(self.source, self.target)
        first = import_code.apply(self.source, self.target, planned, "public")
        # source を進める
        (self.source / "tools/tool.py").write_text("# v3\n")
        git(self.source, "add", "tools/tool.py")
        git(self.source, "commit", "-qm", "v3")
        planned2 = import_code.plan(self.source, self.target)
        self.assertEqual(planned2["updated"], ["tools/tool.py"])
        real = import_code.atomic_write

        def fail_on_manifest(path, data, mode=None):
            if str(path).endswith("code-pin.json"):
                raise OSError("disk full")
            return real(path, data, mode=mode)

        with mock.patch.object(import_code, "atomic_write",
                               fail_on_manifest):
            with self.assertRaises(OSError):
                import_code.apply(self.source, self.target, planned2,
                                  "public")
        # manifest は旧 pin のまま（半端な上書きなし）。実ツリーとの差は
        # --check が検出し、再実行で復旧できる。
        manifest = json.loads(
            (self.target / import_code.MANIFEST_REL).read_text())
        self.assertEqual(manifest["commit"], first["commit"])
        self.assertEqual((self.target / "tools/tool.py").read_text(),
                         "# v3\n")
        checked = import_code.check(self.target)
        self.assertFalse(checked["ok"])
        self.assertEqual(checked["modified"], ["tools/tool.py"])
        self.assertEqual(list(self.target.rglob("*.tmp*")), [])


if __name__ == "__main__":
    unittest.main()
