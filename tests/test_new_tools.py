"""publish_desired / deploy_worker / worker_admin のテスト。"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import deploy_worker  # noqa: E402
import publish_desired  # noqa: E402
import worker_admin  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_agent_repo(root: Path) -> Path:
    _write(root / ".gitignore", "build/\n__pycache__/\ndesired/\n")
    _write(root / "AGENTS.md", "# agents\n")
    _write(root / "ownership.yaml", "version: 2\nwriters: {}\n")
    _write(root / "config" / "hooks.yaml", """\
hooks:
  - id: muse-brain-heal
    poll_sec: 300
    script: muse-brain-heal.sh
    wake_summary: heal summary
    slot: {kind: poll}
    wake_prompt: "heal failed ({agent})"
    report_condition: failure only
    monitored_by_heartbeat: true
""")
    _write(root / "tools-dist" / "hooks" / "muse-brain-heal.sh",
           "#!/usr/bin/env bash\n# poll=300秒\n")
    agent = root / "agents" / "TestAgent"
    _write(agent / "SOUL.md", "# soul\n")
    _write(agent / "IDENTITY.md", "# identity\n")
    _write(agent / "memory" / "sources" / "recent.md", "recent\n")
    _write(agent / "memory" / "sources" / "index.md", "index\n")
    for args in (["init", "-q"], ["config", "user.name", "t"],
                 ["config", "user.email", "t@example.invalid"],
                 ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    return root


class TestPublishDesired(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = make_agent_repo(self.root / "repo")

    def tearDown(self):
        self.tmp.cleanup()

    def test_discover_and_publish_local(self):
        self.assertEqual(publish_desired.discover_agents(self.repo),
                         ["TestAgent"])
        out_dir = self.root / "out"
        result = publish_desired.publish(
            self.repo, ["TestAgent"], out_dir=out_dir)
        entry = result["agents"][0]
        self.assertEqual(entry["agent"], "TestAgent")
        self.assertEqual(entry["dirty"], False)
        payload = json.loads((out_dir / "TestAgent.json").read_text())
        self.assertEqual(payload["agent"], "TestAgent")
        self.assertEqual(payload["commit"], entry["commit"])
        keys = {c["key"]: c for c in payload["core_files"]}
        self.assertIn("AGENTS.md", keys)
        self.assertEqual(keys["AGENTS.md"]["source"], "build/AGENTS.TestAgent.md")
        self.assertIn("method", keys["AGENTS.md"])
        # desired/ は生成物として gitignore され、publish 後も dirty にならない
        status = subprocess.run(
            ["git", "-C", str(self.repo), "status", "--porcelain"],
            capture_output=True, text=True, check=True).stdout
        self.assertNotIn("desired/", status)
        after = publish_desired.publish(
            self.repo, ["TestAgent"], out_dir=out_dir)
        self.assertFalse(after["agents"][0]["dirty"])
        in_repo = publish_desired.publish(
            self.repo, ["TestAgent"], out_dir=self.repo / "desired")
        self.assertFalse(in_repo["agents"][0]["dirty"])
        status2 = subprocess.run(
            ["git", "-C", str(self.repo), "status", "--porcelain"],
            capture_output=True, text=True, check=True).stdout
        self.assertEqual(status2, "")

    def test_dry_run_with_kv_plans_without_writing(self):
        out_dir = self.root / "out"
        result = publish_desired.publish(
            self.repo, ["TestAgent"], out_dir=out_dir, kv=True,
            wrangler_config=self.root / "wrangler.toml", dry_run=True)
        actions = result["agents"][0]["actions"]
        self.assertEqual([a["action"] for a in actions], ["local", "kv"])
        self.assertTrue(all(a.get("dry_run") for a in actions))
        self.assertFalse(out_dir.exists())

    def test_dry_run_with_kv_blobs_plans_blob_and_pointer(self):
        result = publish_desired.publish(
            self.repo, ["TestAgent"], out_dir=None, kv=True,
            wrangler_config=self.root / "w.toml", dry_run=True,
            kv_blobs=True)
        actions = result["agents"][0]["actions"]
        self.assertEqual([a["action"] for a in actions],
                         ["kv-blob", "kv-pointer"])
        self.assertEqual(len(actions[1]["blob"]), 64)

    def test_dirty_worktree_refused_unless_allow_dirty(self):
        (self.repo / "AGENTS.md").write_text("# dirty\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            publish_desired.publish(self.repo, ["TestAgent"],
                                    out_dir=self.root / "o1")
        ok = publish_desired.publish(self.repo, ["TestAgent"],
                                     out_dir=self.root / "o2",
                                     allow_dirty=True)
        self.assertTrue(ok["agents"][0]["dirty"])

    def test_prune_blobs_removes_only_unreferenced(self):
        calls = {"put": [], "delete": [], "meta": {}}
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "w.toml"
            cfg.write_text("x")
            written = {}

            def fake_put(key, text, wrangler_config, binding, timeout=120,
                         metadata=None):
                calls["put"].append(key)
                calls["meta"][key] = metadata
                written[key] = text

            used = None

            def fake_list(prefix, wrangler_config, binding, timeout=120):
                nonlocal used
                ptr = written["desired:TestAgent"]
                used = json.loads(ptr)["$blob"]
                return [
                    {"name": f"desired-blob:{used}", "metadata": None},
                    {"name": "desired-blob:" + "f" * 64,
                     "metadata": {"created_at": 1}},
                ]

            def fake_delete(key, wrangler_config, binding, timeout=120):
                calls["delete"].append(key)

            with mock.patch.object(publish_desired, "_kv_put_key", fake_put), \
                    mock.patch.object(publish_desired, "_kv_list_entries", fake_list), \
                    mock.patch.object(publish_desired, "_kv_delete_key", fake_delete):
                result = publish_desired.publish(
                    self.repo, ["TestAgent"], out_dir=None, kv=True,
                    kv_blobs=True, prune_blobs=True, wrangler_config=cfg)
        self.assertIn(f"desired-blob:{used}", calls["put"])
        # blob には作成時刻 metadata が付く（猶予判定用）
        self.assertIsInstance(
            calls["meta"][f"desired-blob:{used}"]["created_at"], int)
        self.assertEqual(calls["delete"], ["desired-blob:" + "f" * 64])
        self.assertEqual(result["gc"]["removed"], ["desired-blob:" + "f" * 64])

    def test_prune_blobs_keeps_recent_unreferenced_in_grace(self):
        import time as _time
        now = int(_time.time())
        fresh = "a" * 64
        old = "b" * 64
        legacy = "c" * 64
        calls = {"delete": []}
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "w.toml"
            cfg.write_text("x")
            written = {}

            def fake_put(key, text, wrangler_config, binding, timeout=120,
                         metadata=None):
                written[key] = text

            def fake_list(prefix, wrangler_config, binding, timeout=120):
                used = json.loads(written["desired:TestAgent"])["$blob"]
                return [
                    {"name": f"desired-blob:{used}",
                     "metadata": {"created_at": now}},
                    {"name": f"desired-blob:{fresh}",
                     "metadata": {"created_at": now - 60}},
                    {"name": f"desired-blob:{old}",
                     "metadata": {"created_at": now - 7200}},
                    {"name": f"desired-blob:{legacy}", "metadata": None},
                ]

            def fake_delete(key, wrangler_config, binding, timeout=120):
                calls["delete"].append(key)

            with mock.patch.object(publish_desired, "_kv_put_key", fake_put), \
                    mock.patch.object(publish_desired, "_kv_list_entries", fake_list), \
                    mock.patch.object(publish_desired, "_kv_delete_key", fake_delete):
                result = publish_desired.publish(
                    self.repo, ["TestAgent"], out_dir=None, kv=True,
                    kv_blobs=True, prune_blobs=True, wrangler_config=cfg)
        # 猶予内の新規 blob と使用中 blob は残し、古い孤立だけ消す
        self.assertEqual(
            result["gc"]["removed"],
            [f"desired-blob:{old}", f"desired-blob:{legacy}"])
        self.assertEqual(calls["delete"], result["gc"]["removed"])
        self.assertEqual(
            result["gc"]["kept_recent"], [f"desired-blob:{fresh}"])

    def test_kv_requires_wrangler_config(self):
        with self.assertRaises(ValueError):
            publish_desired.publish(self.repo, ["TestAgent"], kv=True)

    def test_prune_blobs_requires_all_agents(self):
        with self.assertRaises(ValueError):
            publish_desired.publish(
                self.repo, ["TestAgent", "GhostAgent"], out_dir=None,
                kv=True, kv_blobs=True, prune_blobs=True,
                wrangler_config=self.root / "w.toml")

    def test_prune_blobs_without_kv_refused(self):
        # --kv 無しだと used_blobs が空になり全 blob を消し得るため拒否
        with self.assertRaises(ValueError):
            publish_desired.publish(
                self.repo, ["TestAgent"], out_dir=None, kv=False,
                kv_blobs=True, prune_blobs=True,
                wrangler_config=self.root / "w.toml")

    def test_no_agents(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(publish_desired.publish(empty, []),
                         {"agents": [], "note": "no agents under agents/"})

    def test_main_all_with_no_agents_returns_error(self):
        empty = self.root / "empty2"
        empty.mkdir()
        self.assertEqual(
            publish_desired.main(["--repo", str(empty), "--all"]), 1)

    def test_main_cli(self):
        out_dir = self.root / "cli-out"
        rc = publish_desired.main([
            "--repo", str(self.repo), "--all", "--out-dir", str(out_dir)])
        self.assertEqual(rc, 0)
        self.assertTrue((out_dir / "TestAgent.json").is_file())


class TestDeployWorker(unittest.TestCase):
    def setUp(self):
        self.toml = (REPO_ROOT / "workers" / "wrangler.toml").read_text()

    def test_render_substitutes_and_disables_preview(self):
        import tomllib
        base = self.toml.replace("preview_urls = false\n", "")
        out = deploy_worker.render_wrangler_toml(
            base, "a011d712-bcdd-4e27-ae4a-0c8f413069bc",
            "af72eae4e1254dffbce1074627ea2963")
        self.assertNotIn("REPLACE_WITH", out)
        parsed = tomllib.loads(out)
        self.assertIs(parsed.get("preview_urls"), False)
        self.assertIsInstance(parsed.get("d1_databases"), list)
        self.assertIsInstance(parsed.get("kv_namespaces"), list)

    def test_render_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            deploy_worker.render_wrangler_toml(self.toml, "bad", "bad")
        with self.assertRaises(ValueError):
            deploy_worker.render_wrangler_toml("name = x\n", "a" * 32, "b" * 32)

    def test_dry_run_plan_hides_secret_and_token(self):
        with tempfile.TemporaryDirectory() as td:
            token_file = Path(td) / "admin.token"
            token_file.write_text("super-secret-token-value\n")
            result = deploy_worker.deploy(
                REPO_ROOT, "a011d712-bcdd-4e27-ae4a-0c8f413069bc",
                "af72eae4e1254dffbce1074627ea2963", token_file)
            self.assertFalse(result["apply"])
            dumped = json.dumps(result)
            self.assertNotIn("super-secret-token-value", dumped)
            self.assertNotIn(hashlib.sha256(
                b"super-secret-token-value\n").hexdigest()[:16], dumped)
            labels = [c["label"] for c in result["commands"]]
            self.assertEqual(labels, [
                "apply D1 schema", "set admin secret", "deploy worker"])

    def test_staging_and_rollback_dry_run(self):
        with tempfile.TemporaryDirectory() as td:
            token_file = Path(td) / "admin.token"
            token_file.write_text("tok\n")
            staged = deploy_worker.deploy(
                REPO_ROOT, "a011d712-bcdd-4e27-ae4a-0c8f413069bc",
                "af72eae4e1254dffbce1074627ea2963", token_file,
                staging=True)
            self.assertEqual(staged["worker"], "brainstitch-sync-staging")
            self.assertFalse(staged["apply"])
        rb = deploy_worker.rollback(
            REPO_ROOT, "a011d712-bcdd-4e27-ae4a-0c8f413069bc",
            "af72eae4e1254dffbce1074627ea2963")
        self.assertFalse(rb["apply"])
        self.assertIn("rollback", rb["command"])
        rc = deploy_worker.main([
            "--d1-id", "a011d712-bcdd-4e27-ae4a-0c8f413069bc",
            "--kv-id", "af72eae4e1254dffbce1074627ea2963", "--rollback"])
        self.assertEqual(rc, 0)

    def test_worker_version_single_source(self):
        import re as _re
        version = deploy_worker.read_worker_version(REPO_ROOT)
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        pkg = json.loads((REPO_ROOT / "workers" / "package.json").read_text())
        self.assertEqual(pkg["version"], version)
        router = (REPO_ROOT / "workers" / "src" / "router.js").read_text()
        self.assertIn("WORKER_VERSION", router)
        self.assertNotIn(_re.escape(version), router.replace(
            "version.js", ""))  # router に版数を直書きしない

    def test_deploy_apply_writes_record_dry_run_does_not(self):
        with tempfile.TemporaryDirectory() as td:
            token_file = Path(td) / "admin.token"
            token_file.write_text("tok\n")
            log = Path(td) / "state" / "deploy-log.jsonl"
            ids = ("a011d712-bcdd-4e27-ae4a-0c8f413069bc",
                   "af72eae4e1254dffbce1074627ea2963")
            dry = deploy_worker.deploy(REPO_ROOT, *ids, token_file,
                                       deploy_log=log)
            self.assertEqual(dry["version"],
                             deploy_worker.read_worker_version(REPO_ROOT))
            self.assertFalse(log.exists())
            state = {"commit": "abc123", "dirty": False}
            with mock.patch.object(deploy_worker, "_run", return_value=""), \
                    mock.patch.object(deploy_worker, "git_state",
                                      return_value=state):
                result = deploy_worker.deploy(
                    REPO_ROOT, *ids, token_file, apply=True, deploy_log=log)
            self.assertTrue(result["deployed"])
            record = json.loads(log.read_text().strip())
            self.assertEqual(record["action"], "deploy")
            self.assertEqual(record["version"], dry["version"])
            self.assertEqual(record["commit"], "abc123")
            self.assertEqual(record["dirty"], False)
            self.assertIn("ts", record)
            self.assertNotIn("tok", log.read_text())

    def test_deploy_apply_refuses_dirty_worktree(self):
        with tempfile.TemporaryDirectory() as td:
            token_file = Path(td) / "admin.token"
            token_file.write_text("tok\n")
            with mock.patch.object(
                    deploy_worker, "git_state",
                    return_value={"commit": "abc123", "dirty": True}):
                with self.assertRaises(ValueError):
                    deploy_worker.deploy(
                        REPO_ROOT, "a011d712-bcdd-4e27-ae4a-0c8f413069bc",
                        "af72eae4e1254dffbce1074627ea2963", token_file,
                        apply=True, deploy_log=Path(td) / "log.jsonl")

    def test_read_admin_hash(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tok"
            p.write_text("abc\n")
            self.assertEqual(
                deploy_worker.read_admin_hash(p),
                hashlib.sha256(b"abc").hexdigest())
            with self.assertRaises(ValueError):
                deploy_worker.read_admin_hash(Path(td) / "missing")


class _AdminHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, payload):
        raw = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _auth(self):
        return self.headers.get("Authorization")

    def do_POST(self):
        if self._auth() != "Bearer admin-tok":
            self._send(401, {"error": "unauthorized"})
            return
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode())
        self.server.state["issued"] = body["agent"]
        self._send(201, {"ok": True, "agent": body["agent"],
                         "token": "new-token-123",
                         "created_at": "2026-12-21T00:00:00Z"})

    def do_GET(self):
        if self._auth() != "Bearer admin-tok":
            self._send(401, {"error": "unauthorized"})
            return
        self._send(200, {"agents": [{
            "agent": "TestAgent", "disabled": False,
            "created_at": "2026-12-21T00:00:00Z",
            "conformance": "ok",
            "received_at": self.server.state["received_at"],
            "reported_at": self.server.state["received_at"],
            "desired_commit": "abc", "drift_count": 0,
        }]})

    def do_DELETE(self):
        if self._auth() != "Bearer admin-tok":
            self._send(401, {"error": "unauthorized"})
            return
        self._send(200, {"ok": True, "agent": "TestAgent", "disabled": True})


class TestWorkerAdmin(unittest.TestCase):
    def _server(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _AdminHandler)
        httpd.state = {
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        return httpd, t, base

    def test_issue_saves_token_file_mode_600_and_hides_it(self):
        httpd, t, base = self._server()
        try:
            with tempfile.TemporaryDirectory() as td:
                out = Path(td) / "agent.token"
                result = worker_admin.issue(
                    base, "admin-tok", "NewAgent", out=out)
                self.assertNotIn("new-token-123", json.dumps(result))
                self.assertEqual(out.read_text().strip(), "new-token-123")
                self.assertEqual(os.stat(out).st_mode & 0o777, 0o600)
                self.assertEqual(httpd.state["issued"], "NewAgent")

                # --out なしは応答のトークンをそのまま返す
                direct = worker_admin.issue(base, "admin-tok", "Other")
                self.assertEqual(direct["token"], "new-token-123")
        finally:
            httpd.shutdown(); httpd.server_close(); t.join(5)

    def test_summary_marks_stale_and_revoked(self):
        httpd, t, base = self._server()
        try:
            old = (datetime.now(timezone.utc)
                   - timedelta(hours=2)).isoformat()
            httpd.state["received_at"] = old
            result = worker_admin.summary(
                base, "admin-tok", stale_sec=3600)
            row = result["agents"][0]
            self.assertTrue(row["stale"])
            now = datetime.now(timezone.utc)
            httpd.state["received_at"] = now.isoformat()
            result = worker_admin.summary(
                base, "admin-tok", stale_sec=3600, now=now)
            self.assertFalse(result["agents"][0]["stale"])
            revoked = worker_admin.api_request(
                base, "DELETE",
                "/v1/admin/agents?agent=TestAgent", "admin-tok")
            self.assertTrue(revoked["disabled"])
        finally:
            httpd.shutdown(); httpd.server_close(); t.join(5)

    def test_summary_fail_on_problems_cli(self):
        httpd, t, base = self._server()
        try:
            old = (datetime.now(timezone.utc)
                   - timedelta(hours=2)).isoformat()
            httpd.state["received_at"] = old
            with tempfile.TemporaryDirectory() as td:
                tf = Path(td) / "admin.token"
                tf.write_text("admin-tok\n")
                rc = worker_admin.main([
                    "--api-base", base, "--token-file", str(tf),
                    "summary", "--stale-sec", "3600", "--fail-on-problems"])
                self.assertEqual(rc, 1)
                httpd.state["received_at"] = datetime.now(
                    timezone.utc).isoformat()
                rc = worker_admin.main([
                    "--api-base", base, "--token-file", str(tf),
                    "summary", "--stale-sec", "3600", "--fail-on-problems"])
                self.assertEqual(rc, 0)
        finally:
            httpd.shutdown(); httpd.server_close(); t.join(5)

    def test_errors_wrap_and_token_not_logged(self):
        httpd, t, base = self._server()
        try:
            with self.assertRaises(worker_admin.AdminError) as ctx:
                worker_admin.issue(base, "wrong-token", "X")
            self.assertIn("HTTP 401", str(ctx.exception))
            self.assertNotIn("wrong-token", str(ctx.exception))
        finally:
            httpd.shutdown(); httpd.server_close(); t.join(5)
        with self.assertRaises(worker_admin.AdminError):
            worker_admin.load_token(Path("/nonexistent/token"))


class TestSemanticLane(unittest.TestCase):
    def test_build_and_write_proposal(self):
        import semantic_lane
        from brain_common import new_ulid
        sid = new_ulid()
        proposal = semantic_lane.build_fact_proposal(
            claim="example-agent は短い報告を好む",
            source_id=sid, source_kind="statement",
            origin_key="origin-1", recorded_by="example-agent",
            excerpt="短い報告が好き（サンプル）", project="demo",
            now="2026-12-21T00:00:00Z")
        ev = proposal["payload"]["evidence"]
        self.assertFalse(ev["hash_verified"])  # 既定は未照合（過大主張しない）
        verified = semantic_lane.build_fact_proposal(
            claim="example-agent は短い報告を好む",
            source_id=sid, source_kind="statement",
            origin_key="origin-1", recorded_by="example-agent",
            excerpt="短い報告が好き（サンプル）", project="demo",
            now="2026-12-21T00:00:00Z", verified=True)
        self.assertTrue(verified["payload"]["evidence"]["hash_verified"])
        proposal = verified
        self.assertEqual(ev["excerpt_sha256"],
                         semantic_lane.excerpt_sha256(ev["excerpt"]))
        self.assertEqual(ev["date"], "2026-12-21")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "agents" / "example-agent" / "inbox").mkdir(parents=True)
            result = semantic_lane.write_proposal(
                repo, "example-agent", proposal)
            path = Path(result["path"])
            self.assertTrue(path.is_file())
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["kind"], "fact_proposal")
            self.assertEqual(saved["payload"]["evidence"]["source_id"], sid)

    def test_rejects_invalid_provenance(self):
        import semantic_lane
        from brain_common import new_ulid
        sid = new_ulid()
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.build_fact_proposal(
                claim="x", source_id="not-ulid", source_kind="statement",
                origin_key="o", recorded_by="a", excerpt="e")
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.build_fact_proposal(
                claim="x", source_id=sid, source_kind="statement",
                origin_key="o", recorded_by="a", excerpt="e",
                sensitivity="restricted")
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.build_fact_proposal(
                claim="x", source_id=sid, source_kind="statement",
                origin_key="o", recorded_by="a", excerpt="e",
                project="bad slug")


    def test_evidence_entity_topic_proposals(self):
        import semantic_lane
        from brain_common import new_ulid
        fid = new_ulid()
        ev = semantic_lane.build_evidence_add(
            fact_id=fid, source_id=new_ulid(), source_kind="statement",
            origin_key="o2", recorded_by="example-agent", excerpt="ex2",
            verified=True)
        self.assertEqual(ev["kind"], "evidence_add")
        self.assertTrue(ev["payload"]["evidence"]["hash_verified"])
        ent = semantic_lane.build_entity_proposal(
            slug="sample-person", etype="person", name="架空 花子",
            base_revision=0, facts=[fid])
        self.assertEqual(ent["kind"], "entity_proposal")
        self.assertEqual(ent["payload"]["fields"]["facts"], [fid])
        topic = semantic_lane.build_topic_proposal(
            topic_slug="demo", content="x" * 10, base_revision=None)
        self.assertEqual(topic["kind"], "topic_proposal")
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.build_topic_proposal(
                topic_slug="demo", content="x" * 8001)
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.build_entity_proposal(
                slug="bad slug", etype="person", name="x")
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "agents" / "example-agent" / "inbox").mkdir(parents=True)
            r = semantic_lane.write_proposal(repo, "example-agent", ent)
            self.assertEqual(r["kind"], "entity_proposal")
            self.assertTrue(Path(r["path"]).is_file())


    def test_semantic_summary_and_contradictions(self):
        import semantic_lane
        from brain_common import new_ulid
        src = new_ulid()
        suffix = "claim"
        facts = []
        for fid, claim, tier in (
                (new_ulid(), f"Example is 10 {suffix}", "confirmed"),
                (new_ulid(), f"Example is 20 {suffix}", "tentative"),
                (new_ulid(), f"Other is not open {suffix}", "confirmed"),
                (new_ulid(), f"Other is open {suffix}", "confirmed"),
                (new_ulid(), f"Old is 1 {suffix}", "deprecated")):
            facts.append({"id": fid, "claim": claim, "tier": tier,
                          "evidence": [{"source_id": src, "source_kind": "sample",
                                        "date": "2026-01-01",
                                        "excerpt": "ex " * 100,
                                        "hash_verified": True}]})
        findings = semantic_lane.detect_contradictions(facts)
        kinds = [f["kind"] for f in findings]
        self.assertIn("value_conflict", kinds)
        self.assertIn("negation_conflict", kinds)
        self.assertIn("duplicate_source", kinds)
        self.assertNotIn(facts[-1]["id"],
                         [i for f in findings for i in f.get("fact_ids", [])])
        summary = semantic_lane.summarize_fact(facts[0], cap=40)
        self.assertLessEqual(len(summary["claim"]), 41)
        self.assertEqual(summary["evidence_count"], 1)
        self.assertTrue(summary["sources"][0]["hash_verified"])
        self.assertEqual(semantic_lane.summarize_text("  短い   文  ", 40), "短い 文")
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.summarize_text("x", cap=0)
        with self.assertRaises(semantic_lane.ProposalError):
            semantic_lane.summarize_fact({"id": "x"})

    def test_semantic_summary_cli_on_repo(self):
        import semantic_lane
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "memory" / "facts" / "general" / "2026-01").mkdir(parents=True)
            # claim の無い不正エントリは黙って無視（repo の壊れデータで停止しない）
            self.assertEqual(semantic_lane.detect_contradictions([{"claim": ""}]), [])
            self.assertEqual(semantic_lane.detect_contradictions([]), [])
            self.assertEqual(semantic_lane.main(["summary", "--repo", td]) == 0, True)


if __name__ == "__main__":
    unittest.main()
