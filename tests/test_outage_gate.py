"""outage_gate（30分ルール集約）と heartbeat 統合のテスト。

時刻はすべて注入し、実時刻に依存しない。
シナリオ: 発生直後→無音 / 29分→無音 / 31分→報告1回 / 継続→再報告なし /
30分以内復旧→無音 / 報告後復旧→復旧報告1回。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import heartbeat  # noqa: E402
import outage_gate  # noqa: E402

T0 = 1_000_000


def down(entries, now, sig="app=up,public=502", **kw):
    return outage_gate.evaluate(entries, "bbs", sig, healthy=False,
                                now=now, **kw)


def up(entries, now):
    return outage_gate.evaluate(entries, "bbs", "app=up,public=200",
                                healthy=True, now=now)


class GateTest(unittest.TestCase):
    def test_30min_rule_full_cycle(self):
        e = {}
        self.assertEqual(down(e, T0)["action"], "none")            # 発生直後
        self.assertEqual(down(e, T0 + 29 * 60)["action"], "none")  # 29分
        r = down(e, T0 + 31 * 60)                                  # 31分
        self.assertEqual(r["action"], "report")
        self.assertEqual(r["duration_sec"], 31 * 60)
        self.assertEqual(down(e, T0 + 40 * 60)["action"], "none")  # 継続
        self.assertEqual(down(e, T0 + 120 * 60)["action"], "none")
        r = up(e, T0 + 130 * 60)                                   # 報告後復旧
        self.assertEqual(r["action"], "recovered")
        self.assertEqual(up(e, T0 + 131 * 60)["action"], "none")   # 復旧は1回
        self.assertEqual(e, {})

    def test_recovery_within_30min_is_silent(self):
        e = {}
        self.assertEqual(down(e, T0)["action"], "none")
        self.assertEqual(up(e, T0 + 10 * 60)["action"], "none")
        self.assertEqual(e, {})

    def test_signature_change_does_not_reset_first_seen(self):
        e = {}
        down(e, T0, sig="app=down,public=000")
        r = down(e, T0 + 31 * 60, sig="app=up,public=502")
        self.assertEqual(r["action"], "report")
        self.assertEqual(r["first_seen"], T0)
        self.assertEqual(e["bbs"]["signature"], "app=up,public=502")

    def test_realert_after_6h(self):
        e = {}
        down(e, T0)
        self.assertEqual(down(e, T0 + 1800)["action"], "report")
        self.assertEqual(down(e, T0 + 1800 + 6 * 3600 - 1)["action"], "none")
        self.assertEqual(down(e, T0 + 1800 + 6 * 3600)["action"], "report")

    def test_first_seen_hint(self):
        e = {}
        r = down(e, T0, first_seen_hint=T0 - 3600)
        self.assertEqual(r["action"], "report")  # 既に1時間継続と分かる場合

    def test_state_file_roundtrip_and_cli(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "gate.json"
            entries = {}
            down(entries, T0)
            outage_gate.save_entries(state, entries)
            loaded = outage_gate.load_entries(state)
            self.assertEqual(loaded["bbs"]["first_seen"], T0)
            self.assertEqual(outage_gate.load_entries(Path(td) / "nope"), {})


class HeartbeatGateTest(unittest.TestCase):
    """heartbeat: stale でも最終実行から30分未満は無音。"""

    def _setup(self, td):
        logs = Path(td) / "logs"
        logs.mkdir()
        state = Path(td) / "state" / "heartbeat.json"
        return logs, state

    def _write_log(self, logs, hook, finished_ms):
        (logs / f"{hook}.jsonl").write_text(
            json.dumps({"finished_at_ms": finished_ms}) + "\n")

    def test_hook_stop_30min_rule(self):
        hooks = {"muse-brain-heal": 300}  # stale閾値 300*3+600=1500秒
        with tempfile.TemporaryDirectory() as td:
            logs, state = self._setup(td)
            last_ms = T0 * 1000
            self._write_log(logs, "muse-brain-heal", last_ms)
            # 26分後: staleだが30分未満 → 無音
            r = heartbeat.check(logs, state, now_ms=(T0 + 26 * 60) * 1000,
                                hooks=hooks)
            self.assertFalse(r["needs_agent"], r)
            self.assertTrue(r["hooks"]["muse-brain-heal"]["stale"])
            # 31分後: 報告1回
            r = heartbeat.check(logs, state, now_ms=(T0 + 31 * 60) * 1000,
                                hooks=hooks)
            self.assertTrue(r["needs_agent"])
            self.assertEqual([a["hook"] for a in r["alerts"]],
                             ["muse-brain-heal"])
            # 継続: 再報告なし
            r = heartbeat.check(logs, state, now_ms=(T0 + 60 * 60) * 1000,
                                hooks=hooks)
            self.assertFalse(r["needs_agent"], r)
            # 復旧（報告済み）: 復旧報告1回
            self._write_log(logs, "muse-brain-heal", (T0 + 61 * 60) * 1000)
            r = heartbeat.check(logs, state, now_ms=(T0 + 62 * 60) * 1000,
                                hooks=hooks)
            self.assertTrue(r["needs_agent"])
            self.assertEqual([a["hook"] for a in r["recovered"]],
                             ["muse-brain-heal"])
            r = heartbeat.check(logs, state, now_ms=(T0 + 63 * 60) * 1000,
                                hooks=hooks)
            self.assertFalse(r["needs_agent"], r)

    def test_short_stop_is_silent(self):
        hooks = {"muse-brain-heal": 300}
        with tempfile.TemporaryDirectory() as td:
            logs, state = self._setup(td)
            self._write_log(logs, "muse-brain-heal", T0 * 1000)
            r = heartbeat.check(logs, state, now_ms=(T0 + 26 * 60) * 1000,
                                hooks=hooks)
            self.assertFalse(r["needs_agent"])
            self._write_log(logs, "muse-brain-heal", (T0 + 27 * 60) * 1000)
            r = heartbeat.check(logs, state, now_ms=(T0 + 28 * 60) * 1000,
                                hooks=hooks)
            self.assertFalse(r["needs_agent"], r)  # 復旧も無音
            self.assertEqual(r["recovered"], [])


if __name__ == "__main__":
    unittest.main()
