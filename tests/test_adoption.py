"""導入自動化（#49/#50/#51）のテスト。

- 配布スクリプトに agent 固有値の直書きが無い / ローダがバイト同一
- hooks.yaml 正本（slot/wake_prompt/report_condition）と登録JSON生成
- night-sync スロット判定（固定時刻帯・失敗時同日再試行・成功時のみ消費）
- verify_adoption の一括チェック
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import bootstrap  # noqa: E402
import hooks_config  # noqa: E402
import night_sync  # noqa: E402
import verify_adoption  # noqa: E402

HOOKS_DIR = REPO_ROOT / "tools-dist" / "hooks"
JST = ZoneInfo("Asia/Tokyo")


LOADER_SOURCE = """# --- agent.env ローダは共通ファイルに集約（agent_env_loader.sh）---
_mb_loader="$(dirname "$0")/agent_env_loader.sh"
[ -f "$_mb_loader" ] || _mb_loader="$HOME/hooks/scripts/agent_env_loader.sh"
if [ -f "$_mb_loader" ]; then
  source "$_mb_loader"
else
  wake "muse-brain hook配置不足: agent_env_loader.sh が見つからない" \\
    '{"missing": "agent_env_loader.sh"}'
  exit 0
fi"""


class DistScriptsTest(unittest.TestCase):
    def test_no_agent_specific_hardcode(self):
        # agent名の既定値・clone/venvパス・App ID case表・slug直書きが
        # 無いこと（歴史的観測コメント中の agent 名は除く）。
        forbidden = [
            r"MUSE_BRAIN_AGENT:-example-agent",
            r"MUSE_BRAIN_REPO:-\$HOME/muse-brain-curator",
            r"MUSE_BRAIN_PY:-\$HOME/muse-brain-venv",
            r"APP_ID=63\d+", r"INSTALLATION_ID=19\d+",
            r"example-user21python", r"muse-brain-impl",
            r"case \"\$AGENT\"",
        ]
        for path in sorted(HOOKS_DIR.glob("muse-brain-*.sh")):
            text = path.read_text(encoding="utf-8")
            for pattern in forbidden:
                self.assertIsNone(
                    re.search(pattern, text),
                    f"{path.name}: hardcode remains: {pattern}")

    def test_loader_is_shared_single_file(self):
        loader = HOOKS_DIR / "agent_env_loader.sh"
        self.assertTrue(loader.is_file())
        self.assertIn("while IFS='=' read -r _mb_key _mb_val", loader.read_text())
        self.assertNotIn("while IFS='=' read -r _mb_key _mb_val",
                         (HOOKS_DIR / "muse-brain-heal.sh").read_text())
        for path in sorted(HOOKS_DIR.glob("muse-brain-*.sh")):
            text = path.read_text(encoding="utf-8")
            self.assertIn(LOADER_SOURCE, text, path.name)

    def test_bash_syntax(self):
        for path in sorted(HOOKS_DIR.glob("*.sh")):
            r = subprocess.run(["bash", "-n", str(path)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{path.name}: {r.stderr}")

    def _run_hook(self, script: str, env_file: Path, home: Path,
                  extra_env: dict | None = None) -> str:
        runtime = home / "runtime.sh"
        runtime.write_text(
            'silent(){ echo "SILENT $1"; }\n'
            'wake(){ echo "WAKE $1 $2"; }\n', encoding="utf-8")
        env = {**os.environ, "HOME": str(home),
               "HATCH_HOOK_RUNTIME": str(runtime),
               "HATCH_HOOK_DRY_RUN": "1",
               "MUSE_BRAIN_ENV_FILE": str(env_file)}
        for key in list(env):
            if key.startswith("MUSE_BRAIN_") and key != "MUSE_BRAIN_ENV_FILE":
                del env[key]
        env.update(extra_env or {})
        r = subprocess.run(["bash", str(HOOKS_DIR / script)], env=env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_missing_env_wakes_instead_of_wrong_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            out = self._run_hook("muse-brain-heal.sh",
                                 home / "nope.env", home)
            self.assertIn("WAKE", out)
            self.assertIn("MUSE_BRAIN_AGENT", out)

    def test_agent_env_loaded_and_env_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            env_file = home / "agent.env"
            env_file.write_text(
                "MUSE_BRAIN_AGENT=TestAgent\n"
                "MUSE_BRAIN_REPO=~/repo-x\n"
                "MUSE_BRAIN_PY=$HOME/venv/bin/python\n"
                "MUSE_BRAIN_TOKEN=must-not-be-loaded\n",
                encoding="utf-8")
            # dry_run で silent になれば必須キーが揃った証拠。
            out = self._run_hook("muse-brain-heal.sh", env_file, home)
            self.assertIn("SILENT dry run", out)
            self.assertNotIn("must-not-be-loaded", out)


class HooksCanonicalTest(unittest.TestCase):
    def test_real_hooks_yaml_valid_and_check_clean(self):
        hooks, errors = hooks_config.load_hooks(REPO_ROOT)
        self.assertEqual(errors, [])
        self.assertEqual(hooks_config.check_hooks(REPO_ROOT), [])
        for hook in hooks:
            self.assertIn("{agent}", hook["wake_prompt"])
            self.assertTrue(hook["report_condition"].strip())
            self.assertIn(hook["slot"]["kind"], hooks_config.SLOT_KINDS)

    def test_all_hook_scripts_have_dry_run_guard(self):
        # ガード欠落は dry_run でも実処理が走る（2026-12-25 curator
        # が dry_run で起動し PR/Issue を作成）。全 script に必須。
        hooks, errors = hooks_config.load_hooks(REPO_ROOT)
        self.assertEqual(errors, [])
        for hook in hooks:
            text = (HOOKS_DIR / hook["script"]).read_text(
                encoding="utf-8")
            self.assertTrue(
                hooks_config.has_dry_run_guard(text), hook["script"])
        # 言及だけ・silent/exit 無しはガードとみなさない。
        self.assertFalse(hooks_config.has_dry_run_guard(
            'echo "$HATCH_HOOK_DRY_RUN"\n'))
        self.assertFalse(hooks_config.has_dry_run_guard(
            'if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then\n'
            '  echo dry\nfi\n'))

    def test_night_sync_slot_is_daily_fixed(self):
        hooks, _ = hooks_config.load_hooks(REPO_ROOT)
        night = next(h for h in hooks if h["id"] == "muse-brain-night-sync")
        self.assertEqual(night["slot"]["kind"], "daily_fixed")
        self.assertLess(night["slot"]["window_start"],
                        night["slot"]["window_end"])
        # night_sync.py の既定値が正本と一致する（読めない時の保険）。
        self.assertEqual(night_sync.load_slot(REPO_ROOT)["window_start"],
                         night["slot"]["window_start"])

    def test_emit_registration(self):
        hooks, _ = hooks_config.load_hooks(REPO_ROOT)
        reg = hooks_config.build_registration(hooks, agent="TestAgent")
        by_id = {h["id"]: h for h in reg["hooks"]}
        self.assertFalse(by_id["muse-brain-curator"]["register"])
        local = [h for h in reg["hooks"] if h["register"]]
        self.assertEqual(len(local), 5)
        for row in reg["hooks"]:
            self.assertNotIn("{agent}", row["wake_prompt"])
            self.assertIn("TestAgent", row["wake_prompt"])
            self.assertGreater(row["poll_interval_secs"], 0)
        # テンプレート（agent未置換）が生成物と一致する。
        template = json.loads(
            (REPO_ROOT / hooks_config.REGISTRATION_REL)
            .read_text(encoding="utf-8"))
        self.assertEqual(template, hooks_config.build_registration(hooks))
        self.assertEqual(template["placeholders"], ["{agent}"])

    def test_invalid_slot_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(parents=True)
            (root / "tools-dist" / "hooks").mkdir(parents=True)
            (root / "tools-dist" / "hooks" / "x.sh").write_text(
                "# poll=60秒\n", encoding="utf-8")
            (root / "config" / "hooks.yaml").write_text(
                "hooks:\n"
                "  - id: x\n    poll_sec: 60\n    script: x.sh\n"
                "    wake_summary: s\n"
                "    slot: {kind: daily_fixed, timezone: Asia/Tokyo,"
                " window_start: '06:00', window_end: '03:00',"
                " retry_min_interval_sec: 60, max_attempts: 2}\n"
                "    wake_prompt: 'p {agent}'\n"
                "    report_condition: r\n"
                "    monitored_by_heartbeat: true\n", encoding="utf-8")
            _, errors = hooks_config.load_hooks(root)
            self.assertTrue(any("window_start" in e for e in errors),
                            errors)


def _ok_result(pull_action="up-to-date", diffs=None):
    return {"pull": {"action": pull_action}, "core_diffs": diffs or [],
            "calendar": {"missing_suspected": False},
            "needs_agent": bool(diffs) or pull_action in
            {"fetch-failed", "not-ff"}}


class NightSyncSlotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state"
        self.repo = REPO_ROOT  # slot 正本を読むだけ（sync は注入）
        self.home = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, now, result=None, exc=None, force=False):
        def sync_fn(repo, home, agent, do_pull=True, today=None):
            if exc:
                raise exc
            return result if result is not None else _ok_result()
        return night_sync.run_with_slot(
            self.repo, self.home, "TestAgent", self.state,
            now=now, force=force, sync_fn=sync_fn)

    def _at(self, day, hhmm):
        return datetime.fromisoformat(f"2026-12-{day}T{hhmm}:00+09:00")

    def test_baseline_first_run_then_not_due_then_run(self):
        out = self._run(self._at(21, "12:00"))
        self.assertEqual(out["action"], "baseline")
        self.assertFalse(out["needs_agent"])
        # 翌日 window 前は実行しない。
        out = self._run(self._at(22, "02:00"))
        self.assertEqual(out["action"], "not-due")
        # window 内で実行し slot 消費。同日再pollは already-done。
        out = self._run(self._at(22, "03:10"))
        self.assertEqual(out["action"], "done")
        out = self._run(self._at(22, "04:10"))
        self.assertEqual(out["action"], "already-done")

    def test_fetch_failure_retries_same_day_without_wake(self):
        self._run(self._at(21, "12:00"))  # baseline
        out = self._run(self._at(22, "03:10"),
                        result=_ok_result("fetch-failed"))
        self.assertEqual(out["action"], "retry-pending")
        self.assertTrue(out["retry_pending"])
        self.assertFalse(out["needs_agent"])  # 再試行待ちは無言
        # retry 間隔内は待つ。
        out = self._run(self._at(22, "03:30"),
                        result=_ok_result("fetch-failed"))
        self.assertEqual(out["action"], "retry-wait")
        # 間隔後に再試行して成功したら slot 消費。
        out = self._run(self._at(22, "04:10"))
        self.assertEqual(out["action"], "done")
        self.assertEqual(out["attempt"], 2)

    def test_final_failure_wakes_once(self):
        self._run(self._at(21, "12:00"))
        for hhmm in ("03:10", "04:10"):
            out = self._run(self._at(22, hhmm),
                            result=_ok_result("fetch-failed"))
            self.assertFalse(out["needs_agent"], hhmm)
        out = self._run(self._at(22, "05:10"),
                        result=_ok_result("fetch-failed"))
        self.assertEqual(out["action"], "failed")
        self.assertTrue(out["needs_agent"])  # 3回目=上限で wake
        out = self._run(self._at(22, "05:40"),
                        result=_ok_result("fetch-failed"))
        self.assertEqual(out["action"], "already-done")
        self.assertFalse(out["needs_agent"])  # 繰り返し起床しない

    def test_exception_retries_and_window_end_wakes_once(self):
        self._run(self._at(21, "12:00"))
        out = self._run(self._at(22, "05:10"), exc=RuntimeError("boom"))
        self.assertEqual(out["action"], "retry-pending")
        self.assertEqual(out["error"], "RuntimeError")
        self.assertFalse(out["needs_agent"])
        # 次pollが window 終了後: exhausted で1回だけ wake。
        out = self._run(self._at(22, "06:10"), exc=RuntimeError("boom"))
        self.assertEqual(out["action"], "exhausted")
        self.assertTrue(out["needs_agent"])
        out = self._run(self._at(22, "07:10"), exc=RuntimeError("boom"))
        self.assertFalse(out["needs_agent"])

    def test_not_ff_consumes_slot_and_wakes(self):
        self._run(self._at(21, "12:00"))
        out = self._run(self._at(22, "03:10"),
                        result=_ok_result("not-ff"))
        self.assertEqual(out["action"], "done")
        self.assertTrue(out["needs_agent"])

    def test_core_diffs_consume_slot(self):
        self._run(self._at(21, "12:00"))
        out = self._run(self._at(22, "03:10"),
                        result=_ok_result(diffs=["agents_md"]))
        self.assertEqual(out["action"], "done")
        self.assertTrue(out["needs_agent"])

    def test_legacy_last_slot_today_skips(self):
        self.state.mkdir(parents=True)
        (self.state / "last-slot").write_text("20261222\n", encoding="utf-8")
        out = self._run(self._at(22, "03:10"))
        self.assertEqual(out["action"], "already-done")
        # 翌日は通常実行（legacy が昨日でも baseline 扱いにしない）。
        out = self._run(self._at(23, "03:10"))
        self.assertEqual(out["action"], "done")

    def test_late_first_run_still_runs(self):
        self._run(self._at(21, "12:00"))
        out = self._run(self._at(22, "09:00"))  # VM停止明け等
        self.assertEqual(out["action"], "done")
        self.assertTrue(out["slot_decision"]["late"])

    def test_force_runs_immediately(self):
        out = self._run(self._at(21, "12:00"), force=True)
        self.assertEqual(out["action"], "done")

    def test_deploy_dirty_without_calendar_key_does_not_crash(self):
        # deploy-dirty の早期 return は calendar を持たない形があり、
        # run_with_slot が result["calendar"] を直接参照すると
        # KeyError で再試行判定ごと落ちた（2027-01-01/02 night-sync
        # 2日連続停止）。calendar 欠落でも wake して再試行に回す。
        self._run(self._at(21, "12:00"))  # baseline
        dirty = {"pull": {"action": "deploy-dirty", "dirty": ["x"]},
                 "needs_agent": True, "core_diffs": []}
        out = self._run(self._at(22, "03:10"), result=dirty)
        self.assertEqual(out["action"], "retry-pending")
        self.assertTrue(out["needs_agent"])  # 人手解消が要るので即 wake


class VerifyAdoptionTest(unittest.TestCase):
    def _py_wrapper(self, home: Path) -> Path:
        """yaml/cryptography import 確認を通すための実行可能ラッパー。"""
        py = home / "venv" / "bin" / "python"
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        py.chmod(0o700)
        return py

    def _setup(self, tmp: Path):
        # public clone にサンプル instance を重ねた検証用 repo を作る
        repo = tmp / "repo"
        bootstrap.bootstrap(REPO_ROOT, repo)
        home = tmp / "home"
        hooks_dir = home / "hooks" / "scripts"
        hooks_dir.mkdir(parents=True)
        for src in (repo / "tools-dist" / "hooks").iterdir():
            if src.suffix in (".sh", ".py"):
                shutil.copyfile(src, hooks_dir / src.name)
        env_file = home / "agent.env"
        hosts = verify_adoption.load_yaml(
            repo / "config" / "hosts.yaml")["hosts"]
        row = next(h for h in hosts if h["agent"] == "example-agent")
        py = self._py_wrapper(home)
        env_file.write_text(
            "MUSE_BRAIN_AGENT=example-agent\n"
            f"MUSE_BRAIN_REPO={repo}\n"
            f"MUSE_BRAIN_PY={py}\n"
            f"MUSE_BRAIN_APP_ID={row['app_id']}\n"
            f"MUSE_BRAIN_INSTALLATION_ID={row['installation_id']}\n",
            encoding="utf-8")
        env_file.chmod(0o600)
        return repo, env_file, hooks_dir

    def test_complete_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, env_file, hooks_dir = self._setup(Path(tmp))
            report = verify_adoption.verify(repo, "example-agent", env_file,
                                            hooks_dir)
            self.assertEqual(report.todo, [], report.render("example-agent"))
            self.assertTrue(report.manual)  # 登録状態は要手動確認
            self.assertIn("完了:", report.render("example-agent"))

    def test_detects_missing_key_and_script_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, env_file, hooks_dir = self._setup(Path(tmp))
            env_file.write_text(
                env_file.read_text(encoding="utf-8")
                .replace("MUSE_BRAIN_APP_ID=", "MUSE_BRAIN_APP_ID_X="),
                encoding="utf-8")
            env_file.chmod(0o644)
            (hooks_dir / "muse-brain-heal.sh").write_text(
                "# hand edited\n", encoding="utf-8")
            (hooks_dir / "muse-brain-heartbeat.sh").unlink()
            report = verify_adoption.verify(repo, "example-agent", env_file,
                                            hooks_dir)
            joined = "\n".join(report.todo)
            self.assertIn("必須キー不足", joined)
            self.assertIn("権限が緩い", joined)
            self.assertIn("hash不一致", joined)
            self.assertIn("未配置", joined)
            # 秘密・ID実値を出さない。
            self.assertNotIn("<your-installation-id>",
                             report.render("example-agent"))

    def test_registry_check_central_must_be_stopped(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, env_file, hooks_dir = self._setup(Path(tmp))
            hooks, _ = hooks_config.load_hooks(repo)
            entries = [{"id": h["id"], "enabled": True,
                        "poll_interval_secs": h["poll_sec"]}
                       for h in hooks]  # curator も有効 = NG
            registry = Path(tmp) / "registry.json"
            registry.write_text(json.dumps({"hooks": entries}),
                                encoding="utf-8")
            report = verify_adoption.verify(repo, "example-agent", env_file,
                                            hooks_dir, registry)
            self.assertTrue(any("central" in t for t in report.todo),
                            report.todo)
            entries = [e for e in entries
                       if e["id"] != "muse-brain-curator"]
            registry.write_text(json.dumps({"hooks": entries}),
                                encoding="utf-8")
            report = verify_adoption.verify(repo, "example-agent", env_file,
                                            hooks_dir, registry)
            self.assertEqual(report.todo, [], report.render("example-agent"))


if __name__ == "__main__":
    unittest.main()
