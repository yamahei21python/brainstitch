"""tools/client.py のテスト。

実行: ~/workspace/tools/muse-brain-venv/bin/python -m unittest discover -s tests -v
（repo ルートから。外部依存なし）

中心は「desired 照合で書き換え検知」の実演:
desired の hash と一致する状態では conformance=ok、ファイルを書き換えると
hash_mismatch として検知され、修復は dry-run では何も変えず、
--apply 相当でのみ安全な範囲（スクリプト配置・symlink）を直す。
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import client  # noqa: E402


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Fixture:
    """tmp 配下に repo / home / 配置先を作り、整合した desired を用意する。"""

    def __init__(self, root: Path):
        self.repo = root / "repo"
        self.home = root / "home"
        self.scripts_dir = root / "bin"
        self.hooks_dir = root / "hooks-bin"
        for d in (self.repo / "tools-dist" / "hooks", self.home,
                  self.scripts_dir, self.hooks_dir):
            d.mkdir(parents=True)

        (self.repo / "tool.sh").write_text("#!/bin/sh\necho tool v1\n")
        (self.scripts_dir / "tool.sh").write_text("#!/bin/sh\necho tool v1\n")
        (self.repo / "AGENTS.md").write_text("# agents\n")
        (self.home / "AGENTS.md").symlink_to(self.repo / "AGENTS.md")
        hook_src = self.repo / "tools-dist" / "hooks" / "muse-brain-heal.sh"
        hook_src.write_text("#!/bin/sh\necho heal\n")
        (self.hooks_dir / "muse-brain-heal.sh").write_text("#!/bin/sh\necho heal\n")

        self.desired = {
            "schema": 1,
            "commit": "abc1234",
            "generated_at": "2026-12-21T00:00:00Z",
            "agent": "TestMuse",
            "hooks": [{
                "id": "muse-brain-heal", "poll_sec": 300,
                "script_sha256": sha("#!/bin/sh\necho heal\n"),
            }],
            "core_files": [{
                "key": "AGENTS.md", "sha256": sha("# agents\n"),
                "method": "symlink",
            }],
            "scripts": [{"path": "tool.sh", "sha256": sha("#!/bin/sh\necho tool v1\n")}],
        }
        desired_dir = self.repo / "desired"
        desired_dir.mkdir()
        (desired_dir / "TestMuse.json").write_text(json.dumps(self.desired))

        self.cfg = client.Config(
            agent="TestMuse", repo=self.repo, home=self.home,
            scripts_dir=self.scripts_dir, hooks_dir=self.hooks_dir,
        )


class TestTamperDetection(unittest.TestCase):
    def test_conforming_state_is_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            self.assertEqual(status["conformance"], "ok")
            self.assertEqual(status["desired_source"], "local")

    def test_rewrite_is_detected_by_hash(self):
        """書き換え検知の実演: 配置済みスクリプトを書き換えると drift になる。"""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            _, status, _ = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "ok")

            (fx.scripts_dir / "tool.sh").write_text("#!/bin/sh\necho tampered\n")

            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "drift")
            self.assertEqual(len(drifts), 1)
            drift = drifts[0]
            self.assertEqual(drift["kind"], "script")
            self.assertEqual(drift["target"], "tool.sh")
            self.assertEqual(drift["reason"], "hash_mismatch")
            self.assertEqual(drift["expected_sha256"], sha("#!/bin/sh\necho tool v1\n"))
            self.assertEqual(drift["actual_sha256"], sha("#!/bin/sh\necho tampered\n"))

    def test_missing_and_core_rewrite_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            (fx.hooks_dir / "muse-brain-heal.sh").unlink()
            # symlink を通常ファイル（書き換え済み）に差し替える
            (fx.home / "AGENTS.md").unlink()
            (fx.home / "AGENTS.md").write_text("# tampered agents\n")

            _, _, drifts = client.run_check(fx.cfg)
            reasons = {(d["kind"], d["reason"]) for d in drifts}
            self.assertIn(("hook", "script_missing"), reasons)
            self.assertIn(("core_file", "not_symlink"), reasons)


class TestRepair(unittest.TestCase):
    def test_dry_run_plan_does_not_change_files_then_apply_fixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            (fx.scripts_dir / "tool.sh").write_text("tampered\n")
            (fx.home / "AGENTS.md").unlink()  # symlink 消失

            desired, _, drifts = client.run_check(fx.cfg)
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            applicable = [a for a in actions if a.applicable]
            self.assertEqual({a.kind for a in applicable},
                             {"install_script", "relink_core_file"})
            # dry-run（計画のみ）ではファイルは変わらない
            self.assertEqual((fx.scripts_dir / "tool.sh").read_text(), "tampered\n")
            self.assertFalse((fx.home / "AGENTS.md").exists())

            results = client.apply_repairs(actions)
            self.assertTrue(all(r["applied"] for r in results))
            _, status, drifts_after = client.run_check(fx.cfg)
            self.assertEqual(drifts_after, [])
            self.assertEqual(status["conformance"], "ok")

    def test_repair_refuses_to_overwrite_regular_core_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            (fx.home / "AGENTS.md").unlink()
            (fx.home / "AGENTS.md").write_text("# local edits\n")

            desired, _, drifts = client.run_check(fx.cfg)
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            relink = [a for a in actions if a.kind == "relink_core_file"]
            self.assertEqual(len(relink), 1)
            self.assertFalse(relink[0].applicable)
            client.apply_repairs(actions)
            self.assertEqual((fx.home / "AGENTS.md").read_text(), "# local edits\n")

    def test_copy_core_disabled_is_not_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            src_dir = fx.repo / "agents" / "TestMuse"
            src_dir.mkdir(parents=True)
            (src_dir / "AGENTS.md").write_text("# generated\n")
            (fx.home / "AGENTS.md").unlink()
            (fx.home / "AGENTS.md").write_text("# tampered\n")
            fx.desired["core_files"] = [{
                "key": "AGENTS.md", "sha256": sha("# generated\n"),
                "method": "copy", "source": "agents/TestMuse/AGENTS.md",
                "enabled": False,
            }]
            (fx.repo / "desired" / "TestMuse.json").write_text(
                json.dumps(fx.desired))
            desired, _, drifts = client.run_check(fx.cfg)
            # enabled: false の core は drift 判定から除外する
            # （同期対象外のため恒常 drift にしない）
            self.assertEqual(
                [d for d in drifts if d["kind"] == "core_file"], [])
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            sync = [a for a in actions if a.kind == "sync_core_file"]
            self.assertEqual(sync, [])
            client.apply_repairs(actions)
            self.assertEqual((fx.home / "AGENTS.md").read_text(), "# tampered\n")

    def test_copy_core_file_content_sync_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            src_dir = fx.repo / "agents" / "TestMuse"
            src_dir.mkdir(parents=True)
            (src_dir / "SOUL.md").write_text("# soul v1\n")
            (fx.home / "SOUL.md").write_text("# soul v1\n")
            fx.desired["core_files"].append({
                "key": "SOUL.md", "sha256": sha("# soul v1\n"),
                "method": "copy", "source": "agents/TestMuse/SOUL.md",
            })
            (fx.repo / "desired" / "TestMuse.json").write_text(
                json.dumps(fx.desired))
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            (fx.home / "SOUL.md").write_text("# tampered\n")
            desired, _, drifts = client.run_check(fx.cfg)
            self.assertEqual(
                [(d["kind"], d["target"], d["reason"]) for d in drifts],
                [("core_file", "SOUL.md", "hash_mismatch")])
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            sync = [a for a in actions if a.kind == "sync_core_file"]
            self.assertEqual(len(sync), 1)
            self.assertTrue(sync[0].applicable)
            backup_dir = Path(tmp) / "backups"
            results = client.apply_repairs(actions, backup_dir=backup_dir,
                                           stamp="20260101T000000Z")
            self.assertEqual((fx.home / "SOUL.md").read_text(), "# soul v1\n")
            b = [r for r in results if r.get("backup")]
            self.assertEqual(len(b), 1)
            backup_path = Path(b[0]["backup"])
            self.assertTrue(backup_path.is_file())
            self.assertEqual(backup_path.read_text(), "# tampered\n")
            self.assertEqual(backup_path.stat().st_mode & 0o777, 0o600)
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            self.assertEqual(status["conformance"], "ok")

    def test_client_lock_prevents_concurrent_apply(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            with client.client_lock(fx.cfg):
                with self.assertRaises(client.ClientError):
                    with client.client_lock(fx.cfg):
                        pass
            # 解除後は取得できる
            with client.client_lock(fx.cfg):
                pass

    def test_repair_refuses_when_source_hash_differs_from_desired(self):
        """repo 側が desired と不一致（未更新）なら配置しない。"""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            (fx.repo / "tool.sh").write_text("#!/bin/sh\necho tool v2 unreleased\n")
            (fx.scripts_dir / "tool.sh").write_text("tampered\n")

            desired, _, drifts = client.run_check(fx.cfg)
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            install = [a for a in actions if a.kind == "install_script"]
            self.assertEqual(len(install), 1)
            self.assertFalse(install[0].applicable)


class TestConfigAndStatus(unittest.TestCase):
    def test_env_file_and_env_override_and_token_not_exposed(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / "agent.env"
            env_file.write_text(
                "# comment\n"
                "MUSE_BRAIN_AGENT=FromFile\n"
                "export MUSE_BRAIN_API_BASE=https://example.workers.dev/\n"
                "MUSE_BRAIN_TOKEN=file-token-value\n"
            )
            cfg = client.load_config(env_file=env_file, environ={})
            self.assertEqual(cfg.agent, "FromFile")
            self.assertEqual(cfg.api_base, "https://example.workers.dev")
            self.assertNotIn("file-token-value", json.dumps(cfg.public_dict()))

            cfg2 = client.load_config(
                env_file=env_file, environ={"MUSE_BRAIN_AGENT": "FromEnv"})
            self.assertEqual(cfg2.agent, "FromEnv")

    def test_status_payload_has_no_body_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            _, status, _ = client.run_check(fx.cfg)
            client.assert_no_body(status)  # 例外が出なければ合格
            with self.assertRaises(client.ClientError):
                client.assert_no_body({"measured": {"body": "secret text"}})

    def test_report_dry_run_does_not_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            fx.cfg.api_base = "https://invalid.example"
            _, status, _ = client.run_check(fx.cfg)
            result = client.report_status(fx.cfg, status, dry_run=True)
            self.assertTrue(result["dry_run"])
            self.assertEqual(result["status"]["agent"], "TestMuse")

    def test_desired_validation_rejects_bad_schema(self):
        with self.assertRaises(client.ClientError):
            client.validate_desired({"schema": 3})
        with self.assertRaises(client.ClientError):
            client.validate_desired({
                "schema": 1, "commit": "x", "generated_at": "t", "agent": "A",
                "hooks": [], "core_files": [],
                "scripts": [{"path": "a.sh", "sha256": "not-hex"}],
            })
        dup = {
            "schema": 1, "commit": "x", "agent": "A",
            "hooks": [], "core_files": [],
            "scripts": [{"path": "a.sh", "sha256": sha("x")},
                        {"path": "a.sh", "sha256": sha("x")}],
        }
        with self.assertRaises(client.ClientError):
            client.validate_desired(dup)
        legacy = {
            "schema": 1, "commit": "x", "agent": "A",
            "hooks": [],
            "core_files": [{"key": "build/AGENTS.A.md", "sha256": sha("x"),
                            "method": "copy"}],
            "scripts": [],
        }
        with self.assertRaises(client.ClientError):
            client.validate_desired(legacy)

    def test_hook_registry_poll_mismatch_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            # registry 未設定: 登録状態不明は乖離にしない
            _, _, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            # registry あり・poll 不一致: 検知する
            registry = Path(tmp) / "hooks.json"
            registry.write_text(json.dumps(
                [{"id": "muse-brain-heal", "poll_sec": 60, "enabled": True}]))
            fx.cfg.hooks_registry = registry
            _, _, drifts = client.run_check(fx.cfg)
            self.assertEqual([(d["kind"], d["reason"]) for d in drifts],
                             [("hook", "poll_mismatch")])

    def test_path_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            fx.desired["scripts"] = [{"path": "../outside.sh", "sha256": sha("x")}]
            (fx.repo / "desired" / "TestMuse.json").write_text(json.dumps(fx.desired))
            _, _, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts[0]["reason"], "missing")


if __name__ == "__main__":
    unittest.main()
