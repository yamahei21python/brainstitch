"""provision_agent（新規VM bootstrap）と配布スクリプト範囲統一のテスト。"""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import bootstrap  # noqa: E402
import provision_agent  # noqa: E402
import script_sync  # noqa: E402
import verify_adoption  # noqa: E402

AGENT = "example-agent"


class FakeRunner:
    """外部コマンドを実行しない runner。venv 作成だけ擬似再現する。"""

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, cmd, **kw):
        self.calls.append(list(cmd))
        joined = " ".join(str(c) for c in cmd)
        if self.fail_on and self.fail_on in joined:
            return SimpleNamespace(returncode=2, stdout="", stderr="boom")
        if len(cmd) >= 4 and cmd[1:3] == ["-m", "venv"]:
            venv = Path(cmd[3])
            bindir = venv / "bin"
            bindir.mkdir(parents=True, exist_ok=True)
            for name in ("python", "pip"):
                p = bindir / name
                p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                p.chmod(0o755)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class DistScopeTest(unittest.TestCase):
    def test_dist_scope_is_shared_between_sync_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "repo" / "tools-dist" / "hooks"
            src.mkdir(parents=True)
            for name in ("agent_env_loader.sh", "muse-brain-heal.sh",
                         "snapshot.py", "README.md", "helper.py",
                         "lib.sh", "patches"):
                p = src / name
                if name == "patches":
                    p.mkdir()
                else:
                    p.write_text(f"# {name}\n", encoding="utf-8")
            names = [p.name for p in script_sync.dist_scripts(src)]
            # 命名規則どおりの3本だけが範囲（helper.py / lib.sh は対象外）
            self.assertEqual(names, ["agent_env_loader.sh",
                                     "muse-brain-heal.sh", "snapshot.py"])
            # 別名ヘルパを足しても sync と verify の範囲は同じ（ズレない）
            hooks_dir = root / "home" / "hooks" / "scripts"
            hooks_dir.mkdir(parents=True)
            for p in script_sync.dist_scripts(src):
                shutil.copyfile(p, hooks_dir / p.name)
            self.assertTrue(all((hooks_dir / n).is_file() for n in names))
            # dist_scripts は verify_adoption でも同じ関数を使う
            self.assertIs(verify_adoption.dist_scripts,
                          script_sync.dist_scripts)


class ProvisionTest(unittest.TestCase):
    def setUp(self):
        # 実VMの system unit 有無に依存しないよう探索先を空dirへ差し替える
        self._sysdir = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(
            verify_adoption, "SYSTEM_UNIT_DIR", Path(self._sysdir.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._sysdir.cleanup)
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.repo = root / "repo"
        bootstrap.bootstrap(REPO_ROOT, self.repo)
        # 実 instance には root USER.md / decisions/ がある（public単体には無い）
        (self.repo / "USER.md").write_text("# user\n", encoding="utf-8")
        (self.repo / "decisions").mkdir(exist_ok=True)
        hosts = self.repo / "config" / "hosts.yaml"
        text = hosts.read_text(encoding="utf-8")
        if "key_path" not in text:
            text = text.replace(
                "    app_id:",
                '    key_path: "~/.config/muse-brain/app-example.pem"\n'
                "    app_id:", 1)
            hosts.write_text(text, encoding="utf-8")
        self.home = root / "home"
        self.home.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _provision(self, runner, **kw):
        kw.setdefault("skip_timer", True)
        return provision_agent.provision(
            self.repo, AGENT, home=self.home, apply=kw.pop("apply", False),
            runner=runner, **kw)

    def test_plan_writes_nothing(self):
        runner = FakeRunner()
        out = self._provision(runner, apply=False)
        self.assertTrue(out["ok"])
        self.assertTrue(all(s["action"] in
                            {"ok", "would-change", "skipped"}
                            for s in out["steps"]), out["steps"])
        self.assertEqual([s["step"] for s in out["steps"]],
                         ["preflight", "venv", "agent.env", "hooks",
                          "registration", "core", "decisions_timer"])
        self.assertFalse((self.home / ".config" / "muse-brain"
                          / "agent.env").exists())
        self.assertFalse((self.home / "hooks" / "scripts").exists())
        self.assertEqual(runner.calls, [])

    def test_apply_converges_and_is_idempotent(self):
        runner = FakeRunner()
        first = self._provision(runner, apply=True)
        self.assertTrue(first["ok"], json.dumps(first, ensure_ascii=False,
                                                indent=1)[:2000])
        self.assertEqual(first["verify"]["todo"], [])
        actions = {s["step"]: s["action"] for s in first["steps"]}
        self.assertEqual(actions["venv"], "changed")
        self.assertEqual(actions["agent.env"], "changed")
        self.assertEqual(actions["hooks"], "changed")
        self.assertEqual(actions["registration"], "changed")
        env_file = self.home / ".config" / "muse-brain" / "agent.env"
        self.assertTrue(env_file.is_file())
        self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
        env = env_file.read_text(encoding="utf-8")
        self.assertIn("MUSE_BRAIN_AGENT=example-agent", env)
        self.assertNotIn("example-agent\nMUSE_BRAIN_AGENT", env)
        # 秘密値は書かない（鍵/token 行が値つきで入らない）
        for key in ("TOKEN", "SECRET", "PASSWORD"):
            for line in env.splitlines():
                if line.startswith(key) or f"_{key}=" in line:
                    self.assertNotIn("=", line)
        # 配布スクリプトは script_sync と同一の範囲で10本配置
        hooks_dir = self.home / "hooks" / "scripts"
        expected = {p.name for p in script_sync.dist_scripts(
            self.repo / "tools-dist" / "hooks")}
        self.assertEqual({p.name for p in hooks_dir.iterdir()}, expected)
        # 2回目は changed なし（冪等）
        second = self._provision(FakeRunner(), apply=True)
        self.assertTrue(second["ok"])
        second_actions = {s["step"]: s["action"]
                          for s in second["steps"]}
        for name in ("venv", "agent.env", "hooks", "registration"):
            self.assertEqual(second_actions[name], "ok", name)
        self.assertEqual(second_actions.get("core"), "ok")
        # 残タスクに App 鍵と hooks 登録が出る（自動作成しない）
        remaining = "\n".join(second["remaining"])
        self.assertIn("Muse hook登録", remaining)
        self.assertIn("App 鍵", remaining)

    def test_env_existing_values_are_never_overwritten(self):
        env_file = self.home / ".config" / "muse-brain" / "agent.env"
        env_file.parent.mkdir(parents=True)
        env_file.write_text("MUSE_BRAIN_AGENT=example-agent\n"
                            "MUSE_BRAIN_APP_ID=999999\n", encoding="utf-8")
        env_file.chmod(0o644)
        out = self._provision(FakeRunner(), apply=True)
        env = env_file.read_text(encoding="utf-8")
        self.assertIn("MUSE_BRAIN_APP_ID=999999", env)  # 既存値を維持
        self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
        # 不足キーは追記される
        self.assertIn("MUSE_BRAIN_INSTALLATION_ID=", env)
        self.assertIn("MUSE_BRAIN_PY=", env)
        # App ID 不一致は verify が未完了として検出（黙って直さない）
        self.assertFalse(out["ok"])
        self.assertTrue(any("App ID" in t for t in out["verify"]["todo"]))

    def test_timer_requires_calendar_repo_and_config(self):
        out = self._provision(FakeRunner(), apply=True, skip_timer=False)
        self.assertTrue(any(s["step"] == "decisions_timer"
                            and s["action"] == "skipped"
                            for s in out["steps"]))
        self.assertTrue(any("AI-activity-calendar" in r
                            for r in out["remaining"]))
        # calendar repo + installer あり、config 無し → awaiting-human
        cal = Path(self.tmp.name) / "calendar"
        inst = cal / "deploy" / "install-project-timer.sh"
        inst.parent.mkdir(parents=True)
        inst.write_text("#!/bin/sh\n", encoding="utf-8")
        runner = FakeRunner()
        out = self._provision(runner, apply=True, skip_timer=False,
                              calendar_repo=cal)
        timer = next(s for s in out["steps"]
                     if s["step"] == "decisions_timer")
        self.assertEqual(timer["action"], "awaiting-human")
        self.assertFalse(any("install-project-timer" in " ".join(c)
                             for c in runner.calls))
        self.assertTrue(any("config" in r for r in out["remaining"]))

    def test_timer_runs_installer_when_config_exists(self):
        cal = Path(self.tmp.name) / "calendar"
        inst = cal / "deploy" / "install-project-timer.sh"
        inst.parent.mkdir(parents=True)
        inst.write_text("#!/bin/sh\n", encoding="utf-8")
        config = Path(self.tmp.name) / "calendar-config.json"
        config.write_text("{}", encoding="utf-8")
        runner = FakeRunner()
        out = self._provision(runner, apply=True, skip_timer=False,
                              calendar_repo=cal, calendar_config=config)
        timer = next(s for s in out["steps"]
                     if s["step"] == "decisions_timer")
        self.assertEqual(timer["action"], "changed", timer)
        self.assertTrue(any(c[:3] == ["bash", str(inst), AGENT]
                            for c in runner.calls), runner.calls)

    def test_timer_second_run_reports_ok_not_changed(self):
        cal = Path(self.tmp.name) / "calendar"
        inst = cal / "deploy" / "install-project-timer.sh"
        inst.parent.mkdir(parents=True)
        inst.write_text("#!/bin/sh\n", encoding="utf-8")
        config = Path(self.tmp.name) / "calendar-config.json"
        config.write_text("{}", encoding="utf-8")
        # 既に設置済みの unit がある状態で installer が内容を変えない
        unit = self.home / ".config" / "systemd" / "user"
        unit.mkdir(parents=True)
        (unit / "ai-activity-project.timer").write_text(
            "[Timer]\n", encoding="utf-8")
        (unit / "ai-activity-project.service").write_text(
            "[Service]\n", encoding="utf-8")
        out = self._provision(FakeRunner(), apply=True, skip_timer=False,
                              calendar_repo=cal, calendar_config=config)
        timer = next(s for s in out["steps"]
                     if s["step"] == "decisions_timer")
        self.assertEqual(timer["action"], "ok", timer)

    def test_optional_components(self):
        runner = FakeRunner()
        out = self._provision(runner, apply=True,
                              with_components=("delegate-launch",
                                               "local-search"))
        actions = {s["step"]: s["action"] for s in out["steps"]}
        self.assertEqual(actions["with:delegate-launch"], "changed")
        dest = self.home / "bin" / "delegate_launch.py"
        self.assertTrue(dest.is_file())
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o755)
        self.assertEqual(actions["with:local-search"], "changed")
        self.assertTrue(any("local-search/install.sh" in " ".join(c)
                            for c in runner.calls))
        bad = self._provision(FakeRunner(), apply=True,
                              with_components=("nope",))
        self.assertFalse(bad["ok"])


class VerifyAdoptionExtrasTest(unittest.TestCase):
    def setUp(self):
        self._sysdir = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(
            verify_adoption, "SYSTEM_UNIT_DIR", Path(self._sysdir.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._sysdir.cleanup)

    def _base(self, tmp: Path):
        repo = tmp / "repo"
        bootstrap.bootstrap(REPO_ROOT, repo)
        home = tmp / "home"
        home.mkdir()
        hooks_dir = home / "hooks" / "scripts"
        hooks_dir.mkdir(parents=True)
        for p in script_sync.dist_scripts(repo / "tools-dist" / "hooks"):
            shutil.copyfile(p, hooks_dir / p.name)
        py = home / "venv" / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        py.chmod(0o700)
        row = verify_adoption.load_yaml(
            repo / "config" / "hosts.yaml")["hosts"]
        row = next(r for r in row if r["agent"] == AGENT)
        env_file = home / "agent.env"
        env_file.write_text(
            f"MUSE_BRAIN_AGENT={AGENT}\n"
            f"MUSE_BRAIN_REPO={repo}\n"
            f"MUSE_BRAIN_PY={py}\n"
            f"MUSE_BRAIN_APP_ID={row['app_id']}\n"
            f"MUSE_BRAIN_INSTALLATION_ID={row['installation_id']}\n",
            encoding="utf-8")
        env_file.chmod(0o600)
        return repo, home, env_file, hooks_dir

    def test_timer_and_core_checks_are_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, env_file, hooks_dir = self._base(Path(tmp))
            # 既定（フラグ無し）は従来どおり core/timer を見ない
            plain = verify_adoption.verify(repo, AGENT, env_file, hooks_dir)
            self.assertEqual(plain.todo, [])
            # --full 相当: timer 未設置で NG、core は未同期で NG
            full = verify_adoption.verify(
                repo, AGENT, env_file, hooks_dir, home=home,
                check_core=True, check_timer=True)
            joined = "\n".join(full.todo)
            self.assertIn("decisions投影timer未設置", joined)
            self.assertIn("コアファイル未同期", joined)

    def test_timer_unit_present_manual_when_no_systemctl(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, env_file, hooks_dir = self._base(Path(tmp))
            unit = home / ".config" / "systemd" / "user"
            unit.mkdir(parents=True)
            (unit / "ai-activity-project.timer").write_text(
                "[Timer]\n", encoding="utf-8")
            self.assertEqual(
                verify_adoption._timer_unit(home)[0], "--user")
            # systemctl が無い環境では要手動確認（NG にはしない）
            import unittest.mock as mock
            with mock.patch.object(verify_adoption.shutil, "which",
                                   return_value=None):
                report = verify_adoption.verify(
                    repo, AGENT, env_file, hooks_dir, home=home,
                    check_timer=True)
            self.assertEqual(report.todo, [])
            self.assertTrue(any("decisions投影timer" in m
                                for m in report.manual))

    def test_timer_system_unit_enabled_despite_user_bus_failure(self):
        # root VM: 旧user unit残存＋system unit有効。userだけ見ると誤判定
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, env_file, hooks_dir = self._base(Path(tmp))
            unit = home / ".config" / "systemd" / "user"
            unit.mkdir(parents=True)
            (unit / "ai-activity-project.timer").write_text(
                "[Timer]\n", encoding="utf-8")
            (Path(self._sysdir.name)
             / "ai-activity-project.timer").write_text(
                "[Timer]\n", encoding="utf-8")

            def fake_run(cmd, **kw):
                if "--user" in cmd:
                    return SimpleNamespace(
                        returncode=1, stdout="",
                        stderr="Failed to connect to bus: No medium found")
                return SimpleNamespace(returncode=0, stdout="enabled\n",
                                       stderr="")

            with mock.patch.object(verify_adoption.shutil, "which",
                                   return_value="/usr/bin/systemctl"), \
                    mock.patch.object(verify_adoption.subprocess, "run",
                                      side_effect=fake_run):
                report = verify_adoption.verify(
                    repo, AGENT, env_file, hooks_dir, home=home,
                    check_timer=True)
            self.assertEqual(report.todo, [])
            self.assertTrue(any("decisions投影timer 登録済み" in m
                                for m in report.done), report.done)


if __name__ == "__main__":
    unittest.main()
