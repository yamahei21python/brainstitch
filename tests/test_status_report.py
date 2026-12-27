"""tools/status_report.py（status 定期報告・送信抑制・失敗リトライ）のテスト。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import status_report  # noqa: E402
from client_core import ClientError, Config  # noqa: E402


def _status(core="a" * 64, commit="abc1234", conformance="ok"):
    return {
        "schema": 1, "agent": "TestMuse",
        "reported_at": "2026-12-26T00:00:00Z",
        "desired_commit": commit, "desired_source": "deploy",
        "conformance": conformance, "drifts": [],
        "core_hashes": {"SOUL.md": core},
        "measured": {"scripts": [], "core_files": [], "hooks": []},
    }


class StatusReportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state_dir = Path(self._tmp.name) / "state"
        self.cfg = Config(agent="TestMuse", api_base="https://sync.example",
                          token="tok-secret", timeout=1.0)
        self._desired = {"schema": 2, "agent": "TestMuse", "commit": "abc1234",
                         "hooks": [], "core_files": [], "scripts": []}

    def _run(self, status, post=None, **kwargs):
        post = post or (lambda cfg, s, dry_run: {
            "ok": True, "received_at": "2026-12-26T00:00:01Z"})
        with mock.patch.object(status_report.client, "run_check",
                               return_value=(self._desired, status, [])), \
                mock.patch.object(status_report.client, "report_status",
                                  side_effect=post) as post_mock:
            out = status_report.report_once(self.cfg, self.state_dir, **kwargs)
        return out, post_mock

    def test_first_report_then_suppressed_then_changed_reported(self):
        out, post = self._run(_status(), now=1000.0)
        self.assertEqual(out["action"], "reported")
        self.assertFalse(out["needs_agent"])
        self.assertEqual(post.call_count, 1)

        # 同一 desired_commit + core_hashes → 送信抑制（D1 書込なし）
        out2, post2 = self._run(_status(), now=1300.0)
        self.assertEqual(out2["action"], "suppressed")
        self.assertEqual(post2.call_count, 0)
        self.assertEqual(out2["consecutive_failures"], 0)

        # core hash が変われば再送
        out3, post3 = self._run(_status(core="b" * 64), now=1600.0)
        self.assertEqual(out3["action"], "reported")
        self.assertEqual(post3.call_count, 1)

        # force は同一でも送る
        out4, post4 = self._run(_status(core="b" * 64), now=1900.0,
                                force=True)
        self.assertEqual(out4["action"], "reported")
        self.assertEqual(post4.call_count, 1)

    def test_failures_increment_and_wake_at_threshold_with_renotify(self):
        def boom(cfg, status, dry_run):
            raise ClientError("POST /v1/status: network error (ConnectionError)")

        out1, _ = self._run(_status(), post=boom, now=1000.0)
        self.assertEqual(out1["action"], "failed")
        self.assertFalse(out1["needs_agent"])
        self.assertEqual(out1["consecutive_failures"], 1)
        out2, _ = self._run(_status(), post=boom, now=1300.0)
        self.assertFalse(out2["needs_agent"])
        self.assertEqual(out2["consecutive_failures"], 2)
        # 3回目で wake
        out3, _ = self._run(_status(), post=boom, now=1600.0)
        self.assertTrue(out3["needs_agent"])
        self.assertEqual(out3["consecutive_failures"], 3)
        self.assertNotIn("tok-secret", json.dumps(out3))
        # 同一窓（6時間未満）の再 wake は抑止
        out4, _ = self._run(_status(), post=boom, now=1900.0)
        self.assertFalse(out4["needs_agent"])
        self.assertEqual(out4["consecutive_failures"], 4)
        # 6時間経過で再 wake
        out5, _ = self._run(_status(), post=boom, now=1600.0 + 6 * 3600)
        self.assertTrue(out5["needs_agent"])

        # 復旧成功で失敗回数リセット・直後は抑制
        out6, post6 = self._run(_status(), now=1600.0 + 7 * 3600)
        self.assertEqual(out6["action"], "reported")
        self.assertEqual(out6["consecutive_failures"], 0)
        self.assertEqual(post6.call_count, 1)
        state = json.loads(
            (self.state_dir / "status-report.json").read_text())
        self.assertEqual(state["consecutive_failures"], 0)
        self.assertNotIn("last_error", state)

    def test_run_check_failure_is_counted_not_silent(self):
        with mock.patch.object(status_report.client, "run_check",
                               side_effect=ClientError("deploy repo not found")):
            out = status_report.report_once(
                self.cfg, self.state_dir, now=1000.0,
                failure_threshold=1)
        self.assertEqual(out["action"], "failed")
        self.assertIn("deploy repo not found", out["error"])
        self.assertTrue(out["needs_agent"])
        state = json.loads((self.state_dir / "status-report.json").read_text())
        self.assertEqual(state["consecutive_failures"], 1)

    def test_retry_after_failure_posts_even_if_fingerprint_matches_last_ok(self):
        # 1回目成功 → 2回目は別 fingerprint で失敗 → 3回目は同じ fingerprint を再送
        out1, _ = self._run(_status(), now=1000.0)
        self.assertEqual(out1["action"], "reported")

        def boom(cfg, status, dry_run):
            raise ClientError("HTTP 503")

        out2, _ = self._run(_status(core="b" * 64), post=boom, now=1300.0)
        self.assertEqual(out2["action"], "failed")
        out3, post3 = self._run(_status(core="b" * 64), now=1600.0)
        self.assertEqual(out3["action"], "reported")
        self.assertEqual(post3.call_count, 1)

    def test_503_is_temporary_and_retries_with_threshold_wake(self):
        def unavailable(cfg, status, dry_run):
            raise ClientError(
                "POST /v1/status: HTTP 503 (d1_unavailable)",
                status=503, code="d1_unavailable")

        out1, _ = self._run(_status(), post=unavailable, now=1000.0)
        self.assertEqual(out1["action"], "failed")
        self.assertTrue(out1["temporary"])
        self.assertTrue(out1["retryable"])
        self.assertEqual(out1["failure_kind"], "temporary_unavailable")
        self.assertEqual(out1["http_status"], 503)
        self.assertEqual(out1["error_code"], "d1_unavailable")
        self.assertIn("will retry", out1["reason"])
        self.assertEqual(out1["consecutive_failures"], 1)
        self.assertFalse(out1["needs_agent"])

        out2, _ = self._run(_status(), post=unavailable, now=1300.0)
        self.assertEqual(out2["consecutive_failures"], 2)
        self.assertFalse(out2["needs_agent"])
        out3, _ = self._run(_status(), post=unavailable, now=1600.0)
        self.assertEqual(out3["consecutive_failures"], 3)
        self.assertTrue(out3["needs_agent"])
        state = json.loads((self.state_dir / "status-report.json").read_text())
        self.assertEqual(state["last_failure_kind"], "temporary_unavailable")
        self.assertEqual(state["last_error_code"], "d1_unavailable")
        self.assertEqual(state["last_http_status"], 503)

        # Recovery clears the failure classification and resets counters.
        out4, _ = self._run(_status(), now=1900.0)
        self.assertEqual(out4["action"], "reported")
        self.assertEqual(out4["consecutive_failures"], 0)
        state = json.loads((self.state_dir / "status-report.json").read_text())
        self.assertNotIn("last_failure_kind", state)
        self.assertNotIn("last_error_code", state)

    def test_payload_400_is_not_confused_with_temporary_outage(self):
        def rejected(cfg, status, dry_run):
            raise ClientError(
                "POST /v1/status: HTTP 400 (unknown field)",
                status=400, code="unknown field")

        out, _ = self._run(_status(), post=rejected, now=1000.0)
        self.assertEqual(out["action"], "failed")
        self.assertFalse(out["temporary"])
        self.assertFalse(out["retryable"])
        self.assertEqual(out["failure_kind"], "payload_rejected")
        self.assertEqual(out["http_status"], 400)
        self.assertEqual(out["error_code"], "unknown field")
        self.assertIn("payload", out["reason"])
        self.assertEqual(out["consecutive_failures"], 1)
        self.assertNotIn("will retry", out["reason"])

    def test_card_error_string_without_status_still_classified_when_http_code_present(self):
        # 既存の ClientError("HTTP 503") 形（status 属性なし）も一時障害扱い。
        out, _ = self._run(
            _status(), post=lambda c, s, dry_run: (_ for _ in ()).throw(
                ClientError("POST /v1/status: HTTP 503")),
            now=1000.0)
        self.assertTrue(out["temporary"])
        self.assertEqual(out["http_status"], 503)
        self.assertEqual(out["failure_kind"], "temporary_unavailable")

    def test_dry_run_does_not_post_or_write_state(self):
        out, post = self._run(_status(), dry_run=True, now=1000.0)
        self.assertEqual(out["action"], "dry-run")
        self.assertEqual(post.call_count, 0)
        self.assertFalse((self.state_dir / "status-report.json").exists())

    def test_cli_missing_env_file_fails_loudly(self):
        rc = status_report.main([
            "--state", str(self.state_dir),
            "--env-file", str(Path(self._tmp.name) / "missing.env"),
        ])
        self.assertEqual(rc, 1)
        self.assertFalse((self.state_dir / "status-report.json").exists())


if __name__ == "__main__":
    unittest.main()
