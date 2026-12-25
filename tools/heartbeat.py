#!/usr/bin/env python3
"""hook poll 停止検知（heartbeat）。

各 muse-brain hook の最終実行時刻を ~/hooks/logs/<id>.jsonl の
最終行 finished_at_ms（無ければ mtime）から読み、状態ファイルに記録する。
poll 間隔の3倍+余裕を超えて止まっていたら障害とみなすが、報告は
outage_gate の30分ルールで集約する: 最終実行から30分未満は無音、
30分以上継続で1回だけ報告（継続中の再報告は6時間に1回）、
復旧報告は報告済みの場合のみ1回。
VM 再構築等で hook が止まっても気づけるようにするのが目的。
heartbeat 自身の停止は検知できない（限界として明記）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# BEGIN GENERATED: hooks poll表 (config/hooks.yaml / tools/hooks_config.py)
# hook id -> poll 秒。手で直さない。config/hooks.yaml を直して
# tools/hooks_config.py --write で再生成する。
HOOKS = {
    "muse-brain-heal": 300,
    "muse-brain-phase05-snapshot": 3600,
    "muse-brain-night-sync": 3600,
    "muse-brain-issue-watch": 60,
}
# END GENERATED: hooks poll表
MARGIN_SEC = 600
REALERT_SEC = 6 * 3600
sys.path.insert(0, str(Path(__file__).resolve().parent))
import outage_gate  # noqa: E402


def last_run_ms(log_path: Path) -> int | None:
    if not log_path.exists():
        return None
    try:
        lines = log_path.read_bytes().splitlines()
        for line in reversed(lines[-5:]):
            try:
                rec = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            ts = rec.get("finished_at_ms") or rec.get("started_at_ms")
            if ts:
                return int(ts)
    except OSError:
        pass
    return int(log_path.stat().st_mtime * 1000)


def check(logs_dir: Path, state_path: Path, now_ms: int | None = None,
          hooks: dict | None = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    hooks = hooks or HOOKS
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text())
        except (ValueError, OSError):
            state = {}
    alerts, recovered, missing, status = [], [], [], {}
    entries = state.get("outage") or {}
    now_sec = now_ms // 1000
    for hook_id, poll in hooks.items():
        last = last_run_ms(logs_dir / f"{hook_id}.jsonl")
        if last is None:
            missing.append(hook_id)
            status[hook_id] = {"last_run_ms": None, "stale": False, "missing": True}
            continue
        age_sec = (now_ms - last) / 1000
        stale = age_sec > poll * 3 + MARGIN_SEC
        status[hook_id] = {"last_run_ms": last, "age_sec": int(age_sec),
                           "poll_sec": poll, "stale": stale}
        # 30分ルール: first_seen は最終実行時刻。stale でも最終実行から
        # 30分未満は無音、30分以上で1回だけ報告する。
        gate = outage_gate.evaluate(
            entries, hook_id, f"stale poll={poll}", healthy=not stale,
            now=now_sec, realert=REALERT_SEC,
            first_seen_hint=last // 1000)
        status[hook_id]["gate_action"] = gate["action"]
        status[hook_id]["reported"] = bool(
            entries.get(hook_id, {}).get("reported"))
        if gate["action"] == "report":
            alerts.append({"hook": hook_id, "age_sec": int(age_sec),
                           "poll_sec": poll, "last_run_ms": last,
                           "duration_sec": gate["duration_sec"]})
        elif gate["action"] == "recovered":
            recovered.append({"hook": hook_id,
                              "duration_sec": gate["duration_sec"]})
    state.pop("alerted", None)  # 旧 dedupe 状態は gate へ移行済み
    state["outage"] = entries
    state["checked_at_ms"] = now_ms
    state["hooks"] = status
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    return {"needs_agent": bool(alerts or recovered), "alerts": alerts,
            "recovered": recovered, "missing": missing, "hooks": status}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs-dir", default=str(Path.home() / "hooks" / "logs"))
    ap.add_argument("--state", default=str(
        Path.home() / "hooks" / "state" / "muse-brain-heartbeat" / "heartbeat.json"))
    ap.add_argument("--now-ms", type=int, default=None,
                    help="現在時刻ms。省略時は MUSE_BRAIN_NOW_MS か実時刻")
    args = ap.parse_args()
    now_ms = args.now_ms
    if now_ms is None and os.environ.get("MUSE_BRAIN_NOW_MS"):
        now_ms = int(os.environ["MUSE_BRAIN_NOW_MS"])
    print(json.dumps(check(Path(args.logs_dir), Path(args.state),
                           now_ms=now_ms), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
