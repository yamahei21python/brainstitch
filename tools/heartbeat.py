#!/usr/bin/env python3
"""hook poll 停止検知（heartbeat）。

各 muse-brain hook の最終実行時刻を ~/hooks/logs/<id>.jsonl の
最終行 finished_at_ms（無ければ mtime）から読み、状態ファイルに記録する。
poll 間隔の3倍+余裕を超えて止まっていたら needs_agent=true。
同一 hook の再通知は6時間に1回まで（dedupe）。
VM 再構築等で hook が止まっても気づけるようにするのが目的。
heartbeat 自身の停止は検知できない（限界として明記）。
"""
from __future__ import annotations

import argparse
import json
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
    alerts, missing, status = [], [], {}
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
        if stale:
            last_alert = state.get("alerted", {}).get(hook_id, 0)
            if now_ms - last_alert >= REALERT_SEC * 1000:
                alerts.append({"hook": hook_id, "age_sec": int(age_sec),
                               "poll_sec": poll, "last_run_ms": last})
                state.setdefault("alerted", {})[hook_id] = now_ms
        else:
            state.get("alerted", {}).pop(hook_id, None)
    state["checked_at_ms"] = now_ms
    state["hooks"] = status
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    return {"needs_agent": bool(alerts), "alerts": alerts,
            "missing": missing, "hooks": status}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs-dir", default=str(Path.home() / "hooks" / "logs"))
    ap.add_argument("--state", default=str(
        Path.home() / "hooks" / "state" / "muse-brain-heartbeat" / "heartbeat.json"))
    args = ap.parse_args()
    print(json.dumps(check(Path(args.logs_dir), Path(args.state)),
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
