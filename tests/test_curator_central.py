"""curator中央化（#48 フェーズ0）のテスト。

- .github/workflows/curator.yml の仕様（トリガー/権限/順序。
  公開側は schedule なし・手動のみ。定期実行は instance 側 workflow）
- config/hooks.yaml の execution: central 検証（hooks_config）
- curate.py の curator-status.json 実数記録
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import curate  # noqa: E402
import hooks_config  # noqa: E402
from brain_common import load_yaml  # noqa: E402


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class CuratorWorkflowTest(unittest.TestCase):
    def setUp(self):
        # 本番 workflow が .github/workflows/curator.yml に配置済み。
        path = REPO_ROOT / ".github/workflows/curator.yml"
        self.text = path.read_text(encoding="utf-8")
        self.data = load_yaml(path)

    def test_dispatch_only_on_public_schedule_on_instance(self):
        self.assertEqual(self.data["name"], "curator")
        # pyyaml は `on:` を True キーとして読む
        triggers = self.data.get("on", self.data.get(True))
        self.assertIn("workflow_dispatch", triggers)
        # 公開 repo はコード正本で実データを持たないため schedule を付けない
        # （定期実行は private instance 側 workflow。workflows は
        # import_code の既定除外なので両者は独立に保たれる）。
        # instance では取り込み manifest（config/code-pin.json）がある。
        is_instance = (REPO_ROOT / "config" / "code-pin.json").is_file()
        if is_instance:
            self.assertEqual(triggers["schedule"],
                             [{"cron": "17 */6 * * *"}])
        else:
            self.assertNotIn("schedule", triggers)

    def test_instance_guard_skips_public_repo(self):
        # 実データ（agents/）が無い public repo で dispatch されても
        # 生成物を commit しないガードが、curate より前にあり、
        # 以降の step がガード結果で条件付けされている。
        steps = self.data["jobs"]["curator"]["steps"]
        guard_at = next(i for i, st in enumerate(steps)
                        if st.get("id") == "guard")
        self.assertIn("[ -d agents ]", steps[guard_at]["run"])
        for st in steps[guard_at + 1:]:
            self.assertEqual(st.get("if"),
                             "steps.guard.outputs.is_instance == 'true'")

    def test_minimal_permissions_and_concurrency(self):
        self.assertEqual(self.data["permissions"], {"contents": "write"})
        self.assertEqual(self.data["concurrency"]["group"], "curator")
        self.assertFalse(self.data["concurrency"]["cancel-in-progress"])

    def test_curate_then_validate_then_commit_order(self):
        steps = self.data["jobs"]["curator"]["steps"]
        runs = [s.get("run", "") for s in steps]
        curate_at = next(i for i, r in enumerate(runs)
                         if "tools/curate.py" in r)
        validate_at = next(i for i, r in enumerate(runs)
                           if "tools/validate.py" in r)
        commit_at = next(i for i, r in enumerate(runs)
                         if "git commit" in r)
        self.assertLess(curate_at, validate_at)
        self.assertLess(validate_at, commit_at)
        # 中央実行は実書き込み（--dry-run なし）で、daemon/App PR 経路の
        # --publish は使わない。commit/push は workflow 側の責務。
        self.assertNotIn("--dry-run", runs[curate_at])
        self.assertNotIn("--publish", runs[curate_at])
        self.assertIn("--agent central", runs[curate_at])
        self.assertIn("--repo-only", runs[validate_at])
        # 変更がある時だけ commit する判定がある
        self.assertIn("git diff --cached --quiet", runs[commit_at])
        self.assertIn("git push origin HEAD:main", runs[commit_at])


class HooksCentralConfigTest(unittest.TestCase):
    def _repo_with_hooks(self, root: Path, curator_extra: str) -> Path:
        _write(root / "config" / "hooks.yaml", f"""\
hooks:
  - id: muse-brain-curator
    poll_sec: 900
    script: muse-brain-curator.sh
    wake_summary: curator summary
    slot: {{kind: central_cron, cron_utc: "17 */6 * * *", timezone: UTC}}
    wake_prompt: "curator failed ({{agent}})"
    report_condition: central only
{curator_extra}""")
        _write(root / "tools-dist" / "hooks" / "muse-brain-curator.sh",
               "#!/usr/bin/env bash\n# poll=900秒\n")
        return root

    def test_central_hook_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with_hooks(
                Path(tmp),
                "    execution: central\n"
                "    centralized: true\n"
                "    monitored_by_heartbeat: false\n")
            hooks, errors = hooks_config.load_hooks(repo)
            self.assertEqual(errors, [])
            # heartbeat poll表には central hook が入らない
            block = hooks_config.render_heartbeat_block(hooks)
            self.assertNotIn("muse-brain-curator", block)
            readme = hooks_config.render_readme_block(hooks)
            self.assertIn("central（登録しない）", readme)

    def test_central_monitored_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with_hooks(
                Path(tmp),
                "    execution: central\n"
                "    centralized: true\n"
                "    monitored_by_heartbeat: true\n")
            _, errors = hooks_config.load_hooks(repo)
            self.assertTrue(any("monitored_by_heartbeat" in e
                                for e in errors))

    def test_centralized_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._repo_with_hooks(
                Path(tmp),
                "    centralized: true\n"
                "    monitored_by_heartbeat: false\n")
            _, errors = hooks_config.load_hooks(repo)
            self.assertTrue(any("conflicts" in e for e in errors))

    def test_real_repo_hooks_check_passes(self):
        self.assertEqual(hooks_config.check_hooks(REPO_ROOT), [])


class CuratorStatusCountsTest(unittest.TestCase):
    def test_status_records_real_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            inbox = repo / "agents" / "TestAgent" / "inbox"
            _write(inbox / "01.json", json.dumps({
                "kind": "topic_proposal",
                "payload": {"topic_slug": "demo", "content": "body"},
            }))
            _write(inbox / "02.json", json.dumps({"kind": "unknown_kind"}))
            _write(inbox / "03.json", json.dumps({"kind": "unknown_kind"}))
            result = curate.process_inbox(repo, dry_run=False, limit=2)
            self.assertEqual(result["processed"], 1)
            self.assertEqual(result["rejected"], 1)
            self.assertEqual(result["pending"], 3)
            self.assertEqual(result["remaining"], 1)
            status = json.loads(
                (repo / "index" / "curator-status.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(status["processed"], 1)
            self.assertEqual(status["rejected"], 1)
            self.assertEqual(status["inbox_pending"], 1)
            self.assertEqual(status["facts_total"], 0)
            self.assertIn("last_run", status)
            # 処理済み2件は消え、limit 超過1件だけ残る
            self.assertEqual(
                sorted(p.name for p in inbox.glob("*.json")), ["03.json"])


if __name__ == "__main__":
    unittest.main()
