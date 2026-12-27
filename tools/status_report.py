#!/usr/bin/env python3
"""status の定期報告（変更制御 ACK 閉ループ・送信抑制つき）。

heal hook（pull/materialize 直後・poll=300秒）と heartbeat hook（poll=900秒）
の両方から呼ばれる。desired は deploy clone のローカル生成、status は
POST /v1/status へ送る。

- 送信抑制: 前回成功報告と desired_commit（deploy clone HEAD）＋ core_hashes
  ＋ conformance/drifts の fingerprint が同一なら POST しない（D1 書込削減）。
  pull/render で HEAD や core hash が変われば fingerprint が変わり送信する。
- 失敗は無言にしない: 失敗回数を状態ファイルへ保存し、次回呼び出しで自動
  リトライする。しきい値（既定3回）連続失敗で needs_agent=true を返し、
  呼び出し側 hook が wake する（同一失敗の再 wake は既定6時間抑止）。
- 状態ファイル: <state>/status-report.json（--state、既定
  ~/hooks/state/status-report）。

出力は JSON 1行。action は reported / suppressed / failed / dry-run。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import client  # noqa: E402
from client_core import ClientError, load_config  # noqa: E402

STATE_NAME = "status-report.json"
DEFAULT_STATE = "~/hooks/state/status-report"
DEFAULT_FAILURE_THRESHOLD = 3
DEFAULT_RENOTIFY_SEC = 6 * 3600
_ERROR_MAX_CHARS = 300


def _failure_info(exc: Exception) -> dict:
    """失敗を「一時障害（503/D1）」と「payload不良」等に分類する。"""
    status = getattr(exc, "status", None)
    if status is None:
        m = re.search(r"\bHTTP (\d{3})\b", str(exc))
        if m:
            status = int(m.group(1))
    code = getattr(exc, "code", None)
    if status == 503:
        return {"failure_kind": "temporary_unavailable", "temporary": True,
                "retryable": True, "http_status": 503,
                "error_code": code or "d1_unavailable"}
    if isinstance(status, int) and status >= 500:
        return {"failure_kind": "temporary_unavailable", "temporary": True,
                "retryable": True, "http_status": status,
                "error_code": code}
    if status == 429:
        return {"failure_kind": "rate_limited", "temporary": True,
                "retryable": True, "http_status": 429,
                "error_code": code}
    if status in (400, 413, 422):
        return {"failure_kind": "payload_rejected", "temporary": False,
                "retryable": False, "http_status": status,
                "error_code": code}
    if isinstance(status, int) and 400 <= status < 500:
        return {"failure_kind": "client_error", "temporary": False,
                "retryable": False, "http_status": status,
                "error_code": code}
    # 接続失敗（status の無い network error）は一時障害として既存の
    # リトライ・連続失敗 wake に乗せる。deploy repo 不在等のローカル
    # エラーは一時障害に混ぜない。
    msg = str(exc)
    if isinstance(exc, ClientError) and (
            "network error" in msg or "too many redirects" in msg):
        return {"failure_kind": "temporary_unavailable", "temporary": True,
                "retryable": True, "http_status": None,
                "error_code": code}
    return {"failure_kind": "local_error", "temporary": False,
            "retryable": False, "http_status": None, "error_code": None}


def _read_state(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / STATE_NAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(state_dir: Path, state: dict) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        tmp = (state_dir / STATE_NAME).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True)
                       + "\n", encoding="utf-8")
        os.replace(tmp, state_dir / STATE_NAME)
    except OSError:
        pass


def status_fingerprint(status: dict) -> str:
    """HEAD（desired_commit）＋ core_hashes ＋ conformance/drifts の指紋。"""
    canonical = {
        "desired_commit": status.get("desired_commit"),
        "core_hashes": status.get("core_hashes") or {},
        "conformance": status.get("conformance"),
        "drifts": status.get("drifts") or [],
    }
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def report_once(cfg, state_dir: Path, now: float | None = None,
                force: bool = False, dry_run: bool = False,
                failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
                renotify_sec: int = DEFAULT_RENOTIFY_SEC) -> dict:
    """1回分の定期報告。needs_agent が True なら呼び出し側が wake する。"""
    now = time.time() if now is None else now
    state_dir = Path(state_dir)
    state = _read_state(state_dir)
    state["last_attempt_epoch"] = now
    failures = int(state.get("consecutive_failures") or 0)
    try:
        _desired, status, _drifts = client.run_check(cfg)
        fingerprint = status_fingerprint(status)
        unchanged = (
            not force
            and bool(state.get("last_ok_epoch"))
            and state.get("fingerprint") == fingerprint
        )
        if unchanged:
            state["consecutive_failures"] = 0
            if not dry_run:
                _write_state(state_dir, state)
            return {
                "needs_agent": False,
                "action": "suppressed",
                "reason": "unchanged desired_commit+core_hashes (already reported)",
                "fingerprint": fingerprint[:16],
                "desired_commit": status.get("desired_commit"),
                "conformance": status.get("conformance"),
                "consecutive_failures": 0,
                "last_ok_epoch": state.get("last_ok_epoch"),
            }
        if dry_run:
            return {
                "needs_agent": False,
                "action": "dry-run",
                "reason": "would post status",
                "fingerprint": fingerprint[:16],
                "desired_commit": status.get("desired_commit"),
                "conformance": status.get("conformance"),
                "consecutive_failures": failures,
            }
        result = client.report_status(cfg, status, dry_run=False)
        state["fingerprint"] = fingerprint
        state["last_ok_epoch"] = now
        state["consecutive_failures"] = 0
        state.pop("last_error", None)
        state.pop("last_failure_signature", None)
        state.pop("last_failure_kind", None)
        state.pop("last_http_status", None)
        state.pop("last_error_code", None)
        _write_state(state_dir, state)
        return {
            "needs_agent": False,
            "action": "reported",
            "fingerprint": fingerprint[:16],
            "desired_commit": status.get("desired_commit"),
            "conformance": status.get("conformance"),
            "received_at": result.get("received_at"),
            "consecutive_failures": 0,
            "last_ok_epoch": now,
        }
    except Exception as exc:
        failures += 1
        state["consecutive_failures"] = failures
        info = _failure_info(exc)
        state["last_failure_kind"] = info["failure_kind"]
        state["last_http_status"] = info["http_status"]
        state["last_error_code"] = info["error_code"]
        error = f"{type(exc).__name__}: {exc}"[:_ERROR_MAX_CHARS]
        state["last_error"] = error
        needs_agent = False
        if failures >= max(1, int(failure_threshold)):
            last_wake = float(state.get("last_wake_epoch") or 0)
            if (not last_wake or renotify_sec <= 0
                    or now - last_wake >= renotify_sec):
                state["last_wake_epoch"] = now
                needs_agent = True
            # payload 不良と一時障害で再 wake 抑止の署名を混同しない。
            state["last_failure_signature"] = hashlib.sha256(
                f"{info['failure_kind']}:{info['http_status']}:"
                f"{info['error_code']}:{error}".encode("utf-8")).hexdigest()[:16]
        if not dry_run:
            _write_state(state_dir, state)
        reason = ("status report failed; will retry on next run"
                  if info["temporary"]
                  else "status report failed; payload/client error (not a temporary outage)")
        return {
            "needs_agent": needs_agent,
            "action": "failed",
            "reason": reason,
            "error": error,
            **info,
            "consecutive_failures": failures,
            "failure_threshold": int(failure_threshold),
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="muse-brain status 定期報告")
    ap.add_argument("--state", default=DEFAULT_STATE)
    ap.add_argument("--env-file", type=Path, default=None)
    ap.add_argument("--agent", default=None)
    ap.add_argument("--api-base", default=None)
    ap.add_argument("--repo", type=Path, default=None)
    ap.add_argument("--deploy-repo", type=Path, default=None)
    ap.add_argument("--home", type=Path, default=None)
    ap.add_argument("--force", action="store_true",
                    help="fingerprint 同一でも送信する")
    ap.add_argument("--dry-run", action="store_true",
                    help="check と判定のみ（POST も状態書込もしない）")
    ap.add_argument("--now", type=float, default=None,
                    help="現在時刻 epoch（テスト用注入）")
    ap.add_argument("--failure-threshold", type=int,
                    default=DEFAULT_FAILURE_THRESHOLD)
    ap.add_argument("--renotify-sec", type=int,
                    default=DEFAULT_RENOTIFY_SEC)
    args = ap.parse_args(argv)
    try:
        cfg = load_config(env_file=args.env_file)
        if args.agent:
            cfg.agent = args.agent
        if args.api_base:
            cfg.api_base = args.api_base.rstrip("/")
        if args.repo:
            cfg.repo = args.repo
        if args.deploy_repo:
            cfg.deploy_repo = args.deploy_repo
        if args.home:
            cfg.home = args.home
        out = report_once(
            cfg, Path(args.state).expanduser(), now=args.now,
            force=args.force, dry_run=args.dry_run,
            failure_threshold=args.failure_threshold,
            renotify_sec=args.renotify_sec)
    except ClientError as exc:
        out = {"needs_agent": False, "action": "failed",
               "reason": "config error", "error": str(exc)[:_ERROR_MAX_CHARS],
               "consecutive_failures": 0}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("action") in ("reported", "suppressed", "dry-run") else 1


if __name__ == "__main__":
    raise SystemExit(main())
