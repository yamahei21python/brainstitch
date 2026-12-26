"""research-archive archive.py のテスト（Boxはスタブ）。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ARCHIVE_PY = Path(__file__).resolve().parent.parent / "scripts" / "archive.py"
spec = importlib.util.spec_from_file_location("archive", ARCHIVE_PY)
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)

STUB_BOX_CLI = r'''
#!/usr/bin/env python3
import hashlib, json, os, sys
from pathlib import Path
STATE = Path(os.environ["STUB_BOX_STATE"])
def load():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"next_id": 1000, "folders": {"0": {"name": "", "parent": None}},
            "files": {}, "uploads": []}
def save(s):
    STATE.write_text(json.dumps(s))
def main():
    s = load()
    argv = sys.argv[1:]
    if argv[:1] == ["refresh"]:
        print(json.dumps({"ok": True})); return 0
    if argv[:1] == ["call-tool"]:
        name = argv[argv.index("--name") + 1]
        args = json.loads(argv[argv.index("--arguments-json") + 1])
        if name == "who_am_i":
            print(json.dumps({"result": {"content": [{"text": json.dumps(
                {"spaceUsed": 12345, "spaceAmount": 10 * 1024**3})} ]}}))
            return 0
        if name == "list_folder_content_by_folder_id":
            if os.environ.get("STUB_FAIL_LIST"):
                print("401 Unauthorized", file=sys.stderr)
                return 1
            fid = str(args["folder_id"]); entries = []
            for i, f in s["folders"].items():
                if f["parent"] == fid:
                    entries.append({"name": f["name"], "id": i,
                                    "etag": "0", "type": "folder"})
            for i, f in s["files"].items():
                if f["parent"] == fid:
                    entries.append({"name": f["name"], "id": i,
                                    "etag": f["etag"], "type": "file"})
            print(json.dumps({"result": {"content": [{"text": json.dumps(
                {"entries": entries, "totalCount": len(entries)})}]}}))
            return 0
        if name == "create_folder":
            fid = str(s["next_id"]); s["next_id"] += 1
            s["folders"][fid] = {"name": args["name"],
                                 "parent": str(args["parent_folder_id"])}
            save(s)
            print(json.dumps({"result": {"content": [{"text": json.dumps(
                {"name": args["name"], "id": fid, "type": "folder"})}]}}))
            return 0
        if name == "get_file_details":
            f = s["files"][str(args["file_id"])]
            print(json.dumps({"result": {"content": [{"text": json.dumps(
                {"id": str(args["file_id"]), "name": f["name"],
                 "size": f["size"], "sha1": f["sha1"],
                 "etag": f["etag"]})}]}}))
            return 0
    if argv[:1] == ["upload"]:
        fail_file = os.environ.get("STUB_FAIL_FILE", "")
        if fail_file and Path(fail_file).exists():
            n = int(Path(fail_file).read_text() or 0)
            if n > 0:
                Path(fail_file).write_text(str(n - 1))
                print("simulated upload failure", file=sys.stderr)
                return 1
        inp = Path(argv[argv.index("--input") + 1])
        name = argv[argv.index("--name") + 1]
        parent = argv[argv.index("--parent-folder-id") + 1]
        data = inp.read_bytes()
        fid = str(s["next_id"]); s["next_id"] += 1
        s["files"][fid] = {"name": name, "parent": parent, "size": len(data),
                           "sha1": hashlib.sha1(data).hexdigest(), "etag": "1"}
        s["uploads"].append(name)
        save(s)
        print(json.dumps({"id": fid, "name": name, "type": "file",
                          "etag": "1", "sha1": s["files"][fid]["sha1"],
                          "size": len(data)}))
        return 0
    if argv[:1] == ["upload-version"]:
        fid = argv[argv.index("--file-id") + 1]
        inp = Path(argv[argv.index("--input") + 1])
        name = argv[argv.index("--name") + 1]
        if "--if-match" in argv:
            etag = argv[argv.index("--if-match") + 1]
            if etag != s["files"][fid]["etag"]:
                print("412 Precondition Failed", file=sys.stderr)
                return 1
        data = inp.read_bytes()
        f = s["files"][fid]
        f.update(name=name, size=len(data),
                 sha1=hashlib.sha1(data).hexdigest(),
                 etag=str(int(f["etag"]) + 1))
        s["uploads"].append(name)
        save(s)
        print(json.dumps({"id": fid, "name": name, "type": "file",
                          "etag": f["etag"], "sha1": f["sha1"],
                          "size": len(data)}))
        return 0
    print("unknown stub command", argv, file=sys.stderr)
    return 1
if __name__ == "__main__":
    raise SystemExit(main())
'''


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name) / "research"
        self.root.mkdir()
        self.stub = Path(self.td.name) / "box-cli-stub"
        self.stub.write_text(STUB_BOX_CLI.lstrip())
        self.stub.chmod(self.stub.stat().st_mode | stat.S_IEXEC)
        self.state = Path(self.td.name) / "stub-state.json"
        os.environ["STUB_BOX_STATE"] = str(self.state)
        os.environ.pop("STUB_FAIL_FILE", None)

    def tearDown(self):
        self.td.cleanup()

    def make_topic(self, name="topic-a", owner="OPPOMuse", old=True):
        topic_dir = self.root / name
        self.assertEqual(archive.main(
            ["init", str(topic_dir), "--owner-agent", owner]), 0)
        (topic_dir / "map.md").write_text("# map\n", encoding="utf-8")
        (topic_dir / "sources" / "a.txt").write_text("hello\n",
                                                      encoding="utf-8")
        if old:
            past = time.time() - 3600
            for p in topic_dir.rglob("*"):
                if p.is_file():
                    os.utime(p, (past, past))
        return topic_dir

    def stub_uploads(self):
        if not self.state.exists():
            return []
        return json.loads(self.state.read_text())["uploads"]

    # --- 受入基準2: init冪等
    def test_init_idempotent(self):
        topic_dir = self.make_topic()
        before = (topic_dir / "topic.json").read_text()
        self.assertEqual(archive.main(
            ["init", str(topic_dir), "--owner-agent", "Other"]), 0)
        self.assertEqual((topic_dir / "topic.json").read_text(), before)
        topic = json.loads(before)
        self.assertEqual(topic["owner_agent"], "OPPOMuse")
        self.assertEqual(topic["status"], "active")
        self.assertTrue((topic_dir / "manifest.jsonl").is_file())

    def test_init_requires_owner(self):
        os.environ.pop("RESEARCH_ARCHIVE_OWNER_AGENT", None)
        self.assertEqual(archive.main(["init", str(self.root / "x")]), 2)

    # --- manifest冪等・sha256全件
    def test_manifest_idempotent_and_sha(self):
        topic_dir = self.make_topic()
        self.assertEqual(archive.main(["manifest", str(topic_dir)]), 0)
        first = (topic_dir / "manifest.jsonl").read_text()
        self.assertEqual(archive.main(["manifest", str(topic_dir)]), 0)
        self.assertEqual((topic_dir / "manifest.jsonl").read_text(), first)
        rows = [json.loads(l) for l in first.splitlines()]
        self.assertTrue(all(r["sha256"] for r in rows))
        self.assertEqual([r["path"] for r in rows],
                         sorted(r["path"] for r in rows))
        self.assertNotIn("topic.json", [r["path"] for r in rows])
        self.assertNotIn("manifest.jsonl", [r["path"] for r in rows])

    # --- log-fetch追記の非破壊
    def test_log_fetch_append_only(self):
        topic_dir = self.make_topic()
        self.assertEqual(archive.main([
            "log-fetch", str(topic_dir), "--url", "https://example.com/a",
            "--path", "sources/a.txt", "--final-url",
            "https://example.com/a2", "--status-code", "200",
            "--reacquirable", "true", "--license-or-login", "public"]), 0)
        first = (topic_dir / "archive-log.jsonl").read_text()
        self.assertEqual(archive.main([
            "log-fetch", str(topic_dir), "--url", "https://example.com/b",
            "--path", "sources/a.txt"]), 0)
        second = (topic_dir / "archive-log.jsonl").read_text()
        self.assertTrue(second.startswith(first))
        self.assertEqual(len(second.splitlines()), 2)
        archive.main(["manifest", str(topic_dir)])
        rows = {json.loads(l)["path"]: json.loads(l)
                for l in (topic_dir / "manifest.jsonl").read_text().splitlines()}
        # 後勝ちだがfinal_url等は2行目に無いのでnull/unknownで固定される
        self.assertEqual(rows["sources/a.txt"]["url"],
                         "https://example.com/b")

    # --- purge / slim実行モード無効
    def test_purge_and_slim_execute_disabled(self):
        topic_dir = self.make_topic()
        self.assertEqual(archive.main(["purge", str(topic_dir)]), 2)
        self.assertEqual(archive.main(
            ["slim", str(topic_dir), "--root", str(self.root)]), 2)
        self.assertEqual(archive.main(
            ["slim", str(topic_dir), "--root", str(self.root),
             "--dry-run"]), 0)

    def test_seal_pin_slim_dry_run(self):
        topic_dir = self.make_topic()
        archive.main(["seal", str(topic_dir)])
        topic = json.loads((topic_dir / "topic.json").read_text())
        self.assertEqual(topic["status"], "sealed")
        self.assertIsNotNone(topic["sealed_at"])
        # pinするとslim候補から除外
        archive.main(["pin", str(topic_dir)])
        result = archive.audit_topics(self.root)
        self.assertTrue(result[0][0]["pinned"])
        archive.main(["unpin", str(topic_dir)])
        archive.main(["unseal", str(topic_dir)])
        topic = json.loads((topic_dir / "topic.json").read_text())
        self.assertEqual(topic["status"], "parked")
        self.assertIsNone(topic["sealed_at"])

    # --- backfill: 既存不変・topic/manifest生成
    def test_backfill_preserves_existing(self):
        topic_dir = self.root / "legacy"
        (topic_dir / "sources").mkdir(parents=True)
        (topic_dir / "map.md").write_text("map", encoding="utf-8")
        (topic_dir / "sources" / "s.txt").write_text("src", encoding="utf-8")
        (topic_dir / "fetch-log.jsonl").write_text(json.dumps(
            {"url": "https://example.com/s", "name": "s",
             "status": "OK"}) + "\n", encoding="utf-8")
        self.assertEqual(archive.main(
            ["backfill", str(self.root), "--owner-agent", "OPPOMuse"]), 0)
        topic = json.loads((topic_dir / "topic.json").read_text())
        self.assertEqual(topic["status"], "parked")
        rows = [json.loads(l) for l in
                (topic_dir / "manifest.jsonl").read_text().splitlines()]
        self.assertTrue(all(r["sha256"] for r in rows))
        src = next(r for r in rows if r["path"] == "sources/s.txt")
        self.assertEqual(src["url"], "https://example.com/s")
        self.assertEqual(src["reacquirable"], "unknown")
        self.assertIsNone(src["final_url"])

    def test_catalog_warns_missing_topic(self):
        self.make_topic()
        bare = self.root / "bare"
        bare.mkdir()
        (bare / "map.md").write_text("x", encoding="utf-8")
        self.assertEqual(archive.main(["catalog", str(self.root)]), 0)
        catalog = (self.root / "CATALOG.md").read_text()
        self.assertIn("bare", catalog)
        self.assertIn("警告", catalog)
        rows = [json.loads(l) for l in
                (self.root / "index.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 2)

    def test_audit_numbers(self):
        self.make_topic()
        per_topic, _dup = archive.audit_topics(self.root)
        t = per_topic[0]
        self.assertGreater(t["total_bytes"], 0)
        self.assertEqual(t["slim_estimate_bytes"], t["sources_bytes"])
        self.assertTrue(t["extracts_uncovered"])
        report = archive.render_audit(per_topic, {}, None)
        self.assertIn("未確認", report)
        report2 = archive.render_audit(per_topic, {},
                                       archive.BOX_WARN_BYTES + 1)
        self.assertIn("警告", report2)

    # --- sync dry-run: Boxに何も作らない
    def test_sync_dry_run_creates_nothing(self):
        topic_dir = self.make_topic()
        result = archive.sync_topic(topic_dir, apply=False,
                                    box_cli=str(self.stub))
        self.assertGreater(result["target_files"], 0)
        self.assertGreater(result["target_bytes"], 0)
        self.assertEqual(self.stub_uploads(), [])
        state = json.loads(self.state.read_text()) \
            if self.state.exists() else {"folders": {"0": {}}}
        self.assertEqual(len(state["folders"]), 1)  # rootのみ

    def test_sync_apply_then_identical_skip(self):
        topic_dir = self.make_topic()
        result = archive.sync_topic(topic_dir, apply=True,
                                    box_cli=str(self.stub))
        self.assertNotIn("error", result)
        uploads = self.stub_uploads()
        self.assertIn("map.md", uploads)
        self.assertIn("manifest.jsonl", uploads)
        self.assertIn("topic-a.topic.json", uploads)   # 状態写し
        self.assertIn("OPPOMuse.jsonl", uploads)       # カタログ
        # 再実行: 同一ファイルはスキップ（冪等）
        result2 = archive.sync_topic(topic_dir, apply=True,
                                     box_cli=str(self.stub))
        self.assertEqual(result2["target_files"], 0)
        topic = json.loads((topic_dir / "topic.json").read_text())
        self.assertEqual(topic["box_path"], "imozuru/OPPOMuse/topic-a")

    def test_sync_apply_aborts_when_listing_fails(self):
        topic_dir = self.make_topic()
        os.environ["STUB_FAIL_LIST"] = "1"
        try:
            with self.assertRaises(SystemExit):
                archive.sync_topic(topic_dir, apply=True,
                                   box_cli=str(self.stub))
            # dry-runは注意表示付きで続行できる
            result = archive.sync_topic(topic_dir, apply=False,
                                        box_cli=str(self.stub))
        finally:
            os.environ.pop("STUB_FAIL_LIST", None)
        self.assertIn("Box一覧取得不可", result["listing_note"])
        self.assertEqual(self.stub_uploads(), [])

    def test_log_fetch_rejects_outside_path(self):
        topic_dir = self.make_topic()
        for bad in ("../../etc/hostname", "/etc/hostname", ""):
            self.assertEqual(archive.main([
                "log-fetch", str(topic_dir),
                "--url", "https://example.com/x", "--path", bad]), 2)
        log = topic_dir / "archive-log.jsonl"
        self.assertNotIn("example.com/x",
                         log.read_text() if log.exists() else "")

    def test_sync_slimmed_not_reuploaded(self):
        topic_dir = self.make_topic()
        topic = json.loads((topic_dir / "topic.json").read_text())
        topic["slimmed_files"] = ["sources/a.txt"]
        (topic_dir / "topic.json").write_text(json.dumps(topic))
        result = archive.sync_topic(topic_dir, apply=True,
                                    box_cli=str(self.stub))
        self.assertIn("sources/a.txt", result["skip_slimmed"])
        self.assertNotIn("a.txt", self.stub_uploads())

    def test_sync_debounce_holds_fresh_files(self):
        topic_dir = self.make_topic(old=False)
        result = archive.sync_topic(topic_dir, apply=False,
                                    debounce_minutes=5,
                                    box_cli=str(self.stub))
        self.assertIn("map.md", result["held_debounce"])
        # 対象はシステム台帳manifest.jsonlのみ（debounce対象外）
        self.assertEqual(result["target_files"], 1)
        self.assertEqual([i["path"] for i in result["plan"]
                          if i["action"].startswith("upload")],
                         ["manifest.jsonl"])

    def test_sync_resume_after_failure(self):
        topic_dir = self.make_topic()
        fail_file = Path(self.td.name) / "fail-count"
        fail_file.write_text("1")
        os.environ["STUB_FAIL_FILE"] = str(fail_file)
        try:
            result = archive.sync_topic(topic_dir, apply=True,
                                        box_cli=str(self.stub))
        finally:
            os.environ.pop("STUB_FAIL_FILE", None)
        self.assertIn("error", result)
        # 再実行で続きから再開し、二重アップロードしない
        result2 = archive.sync_topic(topic_dir, apply=True,
                                     box_cli=str(self.stub))
        self.assertNotIn("error", result2)
        uploads = self.stub_uploads()
        self.assertEqual(uploads.count("map.md"), 1)
        self.assertEqual(uploads.count("a.txt"), 1)

    def test_sync_if_match_conflict_stops(self):
        topic_dir = self.make_topic()
        archive.sync_topic(topic_dir, apply=True, box_cli=str(self.stub))
        # Box側etagを進めて競合を作り、ローカルも変更する
        state = json.loads(self.state.read_text())
        for f in state["files"].values():
            if f["name"] == "map.md":
                f["etag"] = "99"
                f["sha1"] = "0" * 40
                f["size"] = 999
        self.state.write_text(json.dumps(state))
        (topic_dir / "map.md").write_text("# changed\n", encoding="utf-8")
        past = time.time() - 3600
        os.utime(topic_dir / "map.md", (past, past))
        # manifestの既知etagは古いまま → upload-versionで412
        result = archive.sync_topic(topic_dir, apply=True,
                                    box_cli=str(self.stub))
        self.assertIn("error", result)
        self.assertTrue(result["conflict"])

    def test_cli_subprocess_smoke(self):
        topic_dir = self.root / "cli-topic"
        proc = subprocess.run(
            [sys.executable, str(ARCHIVE_PY), "init", str(topic_dir),
             "--owner-agent", "OPPOMuse"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = subprocess.run([sys.executable, str(ARCHIVE_PY), "purge"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
