#!/usr/bin/env python3
"""障害報告の集約ゲート（30分ルール）。

方針（2026-12-25 本人指示）: 障害が30分未満で復旧したら無音。
30分以上継続したら1回だけ報告し、継続中の再報告は realert 間隔
（既定6時間）まで抑止する。復旧報告は「報告済みの場合のみ」1回。

状態は JSON ファイルに key（障害の単位。例: "bbs", hook id）ごとに
{first_seen, last_reported, reported, signature, last_seen} を持つ。
signature（例: "app=down,public=502"）が途中で変わっても同一 key の
継続障害として first_seen はリセットしない（同型集約）。

使い方（shell hook から）:
  outage_gate.py --state FILE --key bbs --signature "app=down,public=502" \
      --status down [--now EPOCH] [--threshold 1800] [--realert 21600]
  stdout に {"action": "none|report|recovered", ...} を出す。
  現在時刻は --now か環境変数 OUTAGE_GATE_NOW（epoch秒）で注入できる
  （テスト用）。--dry-run は状態を書かない。
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

THRESHOLD_SEC = 1800          # 30分未満は無音
REALERT_SEC = 6 * 3600        # 継続中の再報告間隔


def evaluate(entries: dict, key: str, signature: str, healthy: bool,
             now: int, threshold: int = THRESHOLD_SEC,
             realert: int = REALERT_SEC,
             first_seen_hint: int | None = None) -> dict:
    """entries（key->状態）を in-place 更新し、判定結果を返す。

    first_seen_hint: 障害開始が検知より前と分かる場合（heartbeat の
    最終実行時刻など）に渡す。新規 entry の first_seen に使う。
    """
    entry = entries.get(key)
    if healthy:
        if entry and entry.get("reported"):
            result = {"action": "recovered", "key": key,
                      "signature": entry.get("signature", signature),
                      "first_seen": entry.get("first_seen"),
                      "duration_sec": now - int(entry.get("first_seen", now))}
        else:
            result = {"action": "none", "key": key, "signature": signature,
                      "first_seen": None, "duration_sec": 0}
        entries.pop(key, None)
        return result
    if not entry:
        first = first_seen_hint if first_seen_hint is not None else now
        entry = {"first_seen": int(first), "last_reported": 0,
                 "reported": False, "signature": signature,
                 "last_seen": now}
        entries[key] = entry
    entry["signature"] = signature
    entry["last_seen"] = now
    duration = now - int(entry["first_seen"])
    due = duration >= threshold and (
        not entry["reported"]
        or now - int(entry["last_reported"]) >= realert)
    if due:
        entry["reported"] = True
        entry["last_reported"] = now
        action = "report"
    else:
        action = "none"
    return {"action": action, "key": key, "signature": signature,
            "first_seen": entry["first_seen"], "duration_sec": duration,
            "reported": entry["reported"]}


def load_entries(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_entries(path: Path, entries: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(path)  # 原子置換（途中再開・競合で壊れない）


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--signature", default="")
    ap.add_argument("--status", choices=["down", "up"], required=True)
    ap.add_argument("--now", type=int, default=None,
                    help="epoch秒。省略時は OUTAGE_GATE_NOW か現在時刻")
    ap.add_argument("--threshold", type=int, default=THRESHOLD_SEC)
    ap.add_argument("--realert", type=int, default=REALERT_SEC)
    ap.add_argument("--first-seen", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    now = args.now
    if now is None and os.environ.get("OUTAGE_GATE_NOW"):
        now = int(os.environ["OUTAGE_GATE_NOW"])
    if now is None:
        now = int(time.time())
    state_path = Path(args.state)
    entries = load_entries(state_path)
    result = evaluate(entries, args.key, args.signature,
                      healthy=args.status == "up", now=now,
                      threshold=args.threshold, realert=args.realert,
                      first_seen_hint=args.first_seen)
    if not args.dry_run:
        save_entries(state_path, entries)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
