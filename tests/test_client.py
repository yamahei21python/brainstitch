"""tools/client.py のテスト。

実行: python3 -m unittest discover -s tests -v（repo ルートから。外部依存なし）

desired は deploy clone（origin/main 専用の clone）のローカル生成
（desired_state.build_desired_state）を正本とし、API 取得は行わない。

中心は「desired 照合で書き換え検知」の実演:
desired の hash と一致する状態では conformance=ok、ファイルを書き換えると
hash_mismatch として検知され、修復は dry-run では何も変えず、
--apply 相当でのみ安全な範囲（スクリプト配置・symlink・content-sync）を直す。
"""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import client  # noqa: E402
import desired_state  # noqa: E402

AGENTS_MD = "# agents\n"
USER_MD = "# user\n"
SOUL_MD = "# soul\n"
IDENTITY_MD = "# identity\n"
HOOK_SH = "#!/usr/bin/env bash\n# poll=300秒\necho heal\n"
SCRIPT_REL = "tools-dist/hooks/muse-brain-heal.sh"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_deploy_repo(repo: Path) -> Path:
    _write(repo / ".gitignore", "build/\n__pycache__/\ndesired/\n")
    _write(repo / "AGENTS.md", AGENTS_MD)
    _write(repo / "USER.md", USER_MD)
    _write(repo / "ownership.yaml", "version: 2\nwriters: {}\n")
    _write(repo / "config" / "brain.yaml", "phase: 0\n")
    _write(repo / "config" / "hooks.yaml", """\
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
    _write(repo / SCRIPT_REL, HOOK_SH)
    _write(repo / "tools-dist" / "hooks" / "README.md", "# readme\n")
    agent = repo / "agents" / "TestMuse"
    _write(agent / "SOUL.md", SOUL_MD)
    _write(agent / "IDENTITY.md", IDENTITY_MD)
    _write(agent / "memory" / "sources" / "recent.md", "recent\n")
    _write(agent / "memory" / "sources" / "index.md", "index\n")
    for args in (["init", "-q", "-b", "main"],
                 ["config", "user.name", "t"],
                 ["config", "user.email", "t@example.invalid"],
                 ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    return repo


class Fixture:
    """tmp 配下に deploy repo / home / 配置先を作り、整合した状態にする。"""

    def __init__(self, root: Path):
        self.repo = make_deploy_repo(root / "deploy")
        self.home = root / "home"
        self.scripts_dir = root / "bin"
        self.hooks_dir = root / "hooks-bin"
        for d in (self.home, self.scripts_dir, self.hooks_dir):
            d.mkdir(parents=True)

        # home 側を desired と同じ内容で配置（copy 系は実ファイル）
        _write(self.home / "SOUL.md", SOUL_MD)
        _write(self.home / "IDENTITY.md", IDENTITY_MD)
        _write(self.home / "USER.md", USER_MD)
        desired_state.build_desired_state(self.repo, "TestMuse")
        build = self.repo / "build"
        for name in ("PEOPLE_INDEX", "GROUPS_INDEX"):
            target = build / f"{name}.TestMuse.md"
            dest = self.home / ("memory/people" if name == "PEOPLE_INDEX"
                                else "memory/groups") / "INDEX.md"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                dest.symlink_to(target)

        # 配布スクリプトと hook スクリプト
        _write(self.scripts_dir / SCRIPT_REL, HOOK_SH)
        _write(self.hooks_dir / "muse-brain-heal.sh", HOOK_SH)

        self.cfg = client.Config(
            agent="TestMuse", repo=self.repo, deploy_repo=self.repo,
            home=self.home, scripts_dir=self.scripts_dir,
            hooks_dir=self.hooks_dir,
        )


class TestTamperDetection(unittest.TestCase):
    def test_conforming_state_is_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            self.assertEqual(status["conformance"], "ok")
            self.assertEqual(status["desired_source"], "deploy")

    def test_desired_generation_is_local_and_offline(self):
        """desired は deploy clone のローカル生成。API 設定が無くても動く。"""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            fx.cfg.api_base = "https://unreachable.invalid"
            desired, source = client.fetch_desired(fx.cfg)
            self.assertTrue(source.startswith("deploy:"), source)
            self.assertEqual(desired["agent"], "TestMuse")
            self.assertEqual(desired["commit"], subprocess.run(
                ["git", "-C", str(fx.repo), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True).stdout.strip())

    def test_rewrite_is_detected_by_hash(self):
        """書き換え検知の実演: 配置済みスクリプトを書き換えると drift になる。"""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            _, status, _ = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "ok")

            target = fx.scripts_dir / SCRIPT_REL
            target.write_text("#!/bin/sh\necho tampered\n")

            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "drift")
            self.assertEqual(len(drifts), 1)
            drift = drifts[0]
            self.assertEqual(drift["kind"], "script")
            self.assertEqual(drift["target"], SCRIPT_REL)
            self.assertEqual(drift["reason"], "hash_mismatch")
            self.assertEqual(drift["expected_sha256"], sha(HOOK_SH))
            self.assertEqual(drift["actual_sha256"],
                             sha("#!/bin/sh\necho tampered\n"))

    def test_missing_and_core_rewrite_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            (fx.hooks_dir / "muse-brain-heal.sh").unlink()
            # symlink を通常ファイル（書き換え済み）に差し替える
            index = fx.home / "memory" / "people" / "INDEX.md"
            index.unlink()
            index.write_text("# tampered agents\n")

            _, _, drifts = client.run_check(fx.cfg)
            reasons = {(d["kind"], d["reason"]) for d in drifts}
            self.assertIn(("hook", "script_missing"), reasons)
            self.assertIn(("core_file", "not_symlink"), reasons)


class TestRepair(unittest.TestCase):
    def test_dry_run_plan_does_not_change_files_then_apply_fixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            (fx.scripts_dir / SCRIPT_REL).write_text("tampered\n")
            index = fx.home / "memory" / "people" / "INDEX.md"
            index.unlink()  # symlink 消失

            desired, _, drifts = client.run_check(fx.cfg)
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            applicable = [a for a in actions if a.applicable]
            self.assertEqual({a.kind for a in applicable},
                             {"install_script", "relink_core_file"})
            # dry-run（計画のみ）ではファイルは変わらない
            self.assertEqual((fx.scripts_dir / SCRIPT_REL).read_text(),
                             "tampered\n")
            self.assertFalse(index.exists())

            results = client.apply_repairs(actions)
            self.assertTrue(all(r["applied"] for r in results))
            _, status, drifts_after = client.run_check(fx.cfg)
            self.assertEqual(drifts_after, [])
            self.assertEqual(status["conformance"], "ok")

    def test_repair_refuses_to_overwrite_regular_core_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            index = fx.home / "memory" / "people" / "INDEX.md"
            index.unlink()
            index.write_text("# local edits\n")

            desired, _, drifts = client.run_check(fx.cfg)
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            relink = [a for a in actions if a.kind == "relink_core_file"]
            self.assertEqual(len(relink), 1)
            self.assertFalse(relink[0].applicable)
            client.apply_repairs(actions)
            self.assertEqual(index.read_text(), "# local edits\n")

    def test_copy_core_disabled_is_not_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            # AGENTS.md は既定で enabled: false（content-sync 無効）
            (fx.home / "AGENTS.md").write_text("# tampered\n")
            desired, _, drifts = client.run_check(fx.cfg)
            self.assertEqual(
                [d for d in drifts if d["kind"] == "core_file"], [])
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            sync = [a for a in actions if a.kind == "sync_core_file"]
            self.assertEqual(sync, [])
            client.apply_repairs(actions)
            self.assertEqual((fx.home / "AGENTS.md").read_text(),
                             "# tampered\n")

    def test_copy_core_file_content_sync_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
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
            self.assertEqual((fx.home / "SOUL.md").read_text(), SOUL_MD)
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
        """deploy clone 側が desired と不一致（未更新）なら配置しない。"""
        with tempfile.TemporaryDirectory() as tmp:
            fx = Fixture(Path(tmp))
            desired, _, _ = client.run_check(fx.cfg)
            (fx.scripts_dir / SCRIPT_REL).write_text("tampered\n")
            measured = client.measure_local(fx.cfg, desired)
            drifts = client.detect_drift(desired, measured)
            # desired 計算後に deploy clone 側を書き換える（hash がずれる）
            (fx.repo / SCRIPT_REL).write_text("#!/bin/sh\necho v2 unreleased\n")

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
                "MUSE_BRAIN_DEPLOY_REPO=~/deploy-clone\n"
            )
            cfg = client.load_config(env_file=env_file, environ={})
            self.assertEqual(cfg.agent, "FromFile")
            self.assertEqual(cfg.api_base, "https://example.workers.dev")
            self.assertEqual(cfg.deploy_repo,
                             Path("~/deploy-clone").expanduser())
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
            desired, _, _ = client.run_check(fx.cfg)
            desired = dict(desired)
            desired["scripts"] = [{"path": "../outside.sh",
                                   "sha256": sha("x")}]
            measured = client.measure_local(fx.cfg, desired)
            drifts = client.detect_drift(desired, measured)
            self.assertEqual(drifts[0]["reason"], "missing")




class IngestFixture:
    """ingest 3キー（memory_index/alignment_summary/skills_yaml）有効な deploy repo。"""

    def __init__(self, root: Path):
        self.repo = make_deploy_repo(root / "deploy")
        # 3キーを enabled にし、生成元を shrink 閾値(1024B)超えで用意する
        _write(self.repo / "config" / "modes.yaml", """\
sync:
  TestMuse:
    agents_md: {method: content-sync, enabled: false}
    soul_md: {method: content-sync, enabled: true}
    identity_md: {method: content-sync, enabled: true}
    user_md: {method: content-sync, enabled: true}
    memory_index: {method: content-sync, enabled: true}
    alignment_summary: {method: content-sync, enabled: true}
    skills_yaml: {method: content-sync, enabled: true}
    people_index: {method: symlink, enabled: true}
    groups_index: {method: symlink, enabled: true}
""")
        _write(self.repo / "agents" / "TestMuse" / "memory" / "sources"
               / "recent.md", "- 直近項目: " + "あ" * 3000 + "\n")
        _write(self.repo / "agents" / "TestMuse" / "memory" / "sources"
               / "index.md", "## 索引\n- 索引項目\n" + "い" * 3000 + "\n")
        _write(self.repo / "agents" / "TestMuse" / "alignment"
               / "SYNTHESIS.md", "# Alignment\n" + "整列行\n" * 600)
        _write(self.repo / "agents" / "TestMuse" / "config" / "skills.yaml",
               "version: 1\nentries:\n" + "".join(
                   f"  s{i}: {{status: ok}}\n" for i in range(200)))
        for args in (["add", "-A"], ["commit", "-qm", "ingest setup"]):
            subprocess.run(["git", "-C", str(self.repo), *args], check=True)

        self.home = root / "home"
        self.scripts_dir = root / "bin"
        self.hooks_dir = root / "hooks-bin"
        for d in (self.home, self.scripts_dir, self.hooks_dir):
            d.mkdir(parents=True)
        self.cfg = client.Config(
            agent="TestMuse", repo=self.repo, deploy_repo=self.repo,
            home=self.home, scripts_dir=self.scripts_dir,
            hooks_dir=self.hooks_dir,
        )
        desired_state.build_desired_state(self.repo, "TestMuse")
        desired, _ = client.fetch_desired(self.cfg)
        self.desired = desired
        # home を desired に一致させる（copy は実ファイル、symlink は symlink）
        for core in desired["core_files"]:
            dest = self.home / core["key"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            source = self.repo / core["source"]
            if core["method"] == "symlink":
                if not dest.exists():
                    dest.symlink_to(source)
            else:
                shutil.copyfile(source, dest)
        _write(self.scripts_dir / SCRIPT_REL, HOOK_SH)
        _write(self.hooks_dir / "muse-brain-heal.sh", HOOK_SH)


class TestIngestHomeAhead(unittest.TestCase):
    """ingest 対象キーの home 先行を drift から分離（ACK 閉ループ）。"""

    def _append(self, path: Path, text: str = "\n追記: home が進んだ\n"):
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text)

    def test_ingest_only_mismatch_is_ok_with_home_ahead(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = IngestFixture(Path(tmp))
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            self.assertEqual(status["conformance"], "ok")
            self.assertEqual(status["home_ahead"], [])

            for key in ("MEMORY.md",
                        "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md",
                        "config/skills.yaml"):
                self._append(fx.home / key)

            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(drifts, [])
            self.assertEqual(status["conformance"], "ok")
            self.assertEqual(
                {d["target"] for d in status["home_ahead"]},
                {"MEMORY.md",
                 "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md",
                 "config/skills.yaml"})
            self.assertTrue(all(d["reason"] == "home_ahead"
                                for d in status["home_ahead"]))

    def test_non_ingest_mismatch_still_drifts(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = IngestFixture(Path(tmp))
            self._append(fx.home / "USER.md", "\nUSER home edit\n")
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "drift")
            self.assertEqual(
                [(d["target"], d["reason"]) for d in drifts],
                [("USER.md", "hash_mismatch")])
            self.assertEqual(status["home_ahead"], [])

    def test_shrunk_or_missing_ingest_home_is_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = IngestFixture(Path(tmp))
            # 生成物の50%未満まで痩せる → home_ahead ではなく drift
            (fx.home / "MEMORY.md").write_text("short\n", encoding="utf-8")
            _, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "drift")
            self.assertIn("MEMORY.md", {d["target"] for d in drifts})
            self.assertEqual(
                [d["target"] for d in status["home_ahead"]], [])

            # 空ファイルも drift
            (fx.home / "MEMORY.md").write_text("", encoding="utf-8")
            _, status, drifts = client.run_check(fx.cfg)
            self.assertIn("MEMORY.md", {d["target"] for d in drifts})
            self.assertEqual(status["conformance"], "drift")

            # 欠落も drift
            (fx.home / "MEMORY.md").unlink()
            _, status, drifts = client.run_check(fx.cfg)
            self.assertIn(
                ("MEMORY.md", "missing"),
                {(d["target"], d["reason"]) for d in drifts})
            self.assertEqual(status["conformance"], "drift")

    def test_repair_does_not_overwrite_home_ahead(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = IngestFixture(Path(tmp))
            path = fx.home / "MEMORY.md"
            self._append(path)
            before = path.read_text(encoding="utf-8")
            desired, status, drifts = client.run_check(fx.cfg)
            self.assertEqual(status["conformance"], "ok")
            actions = client.plan_repairs(fx.cfg, desired, drifts)
            self.assertEqual(actions, [])
            client.apply_repairs(actions)
            self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_repair_ignores_home_ahead_even_if_passed_in_drift_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = IngestFixture(Path(tmp))
            for key in ("MEMORY.md",
                        "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md",
                        "config/skills.yaml"):
                self._append(fx.home / key)
            desired, status, _drifts = client.run_check(fx.cfg)
            self.assertTrue(status["home_ahead"])
            #  defensive: reason=home_ahead の項目が drifts に混ざっても
            # repair は上書き計画を作らない（hash 一致まで ingest 待ち）。
            actions = client.plan_repairs(
                fx.cfg, desired, list(status["home_ahead"]))
            self.assertEqual(actions, [])

    def test_small_ingest_shrink_is_drift_not_home_ahead(self):
        # 50%超の縮小は小さいファイルでも home_ahead にせず drift。
        import client_measure
        desired = {
            "scripts": [], "hooks": [],
            "core_files": [{
                "key": "config/skills.yaml", "method": "copy",
                "enabled": True, "sha256": "a" * 64,
            }],
        }
        measured = {
            "scripts": [], "hooks": [],
            "core_files": [{
                "key": "config/skills.yaml", "method": "copy",
                "location": "home", "exists": True,
                "is_symlink": False, "sha256": "b" * 64, "size": 100,
            }],
        }
        drifts, home_ahead = client_measure.classify_core(
            desired, measured, {"config/skills.yaml"},
            {"config/skills.yaml": 300})
        self.assertEqual(home_ahead, [])
        self.assertEqual(
            [(d["target"], d["reason"]) for d in drifts],
            [("config/skills.yaml", "hash_mismatch")])


if __name__ == "__main__":
    unittest.main()
