#!/usr/bin/env python3
"""muse-brain 薄いクライアント（中央実行基盤 B案）の CLI エントリ。

GitHub repo=正本 / GHA=バッチ / Cloudflare Workers=同期API に対して、
各 agent 側で動く最小クライアント。Muse 固有の前提を持たず、
Python 3.10+ 標準ライブラリのみで動く（他の AI / 素の cron からも実行可）。

やること:
  1. desired state（あるべき状態、schema:1/2）を deploy clone（origin/main
     専用の受信用 clone）からローカル生成する。git（deploy clone の HEAD）が
     期待 hash の出所で、desired 取得のネットワーク依存は無い。
  2. ローカル実状態を計測する（スクリプト / コアファイル / hook スクリプトの
     sha256 と存在・symlink 状態。hook 登録一覧は取得可能な範囲のみ）。
  3. hash 照合で乖離（drift）を検知する。本文は一切扱わない。
  4. status（hash とメタデータのみ）を POST /v1/status へ報告する。
  5. 安全な自動修復（配布スクリプト配置・symlink 張り直しのみ）。
     既定は dry-run で、--apply を付けたときだけ実施する。

実装は 3 モジュールに分割（このファイルは CLI と run_check のみ）:
  client_core.py    設定・desired 取得/検証・ファイル計測の基本
  client_measure.py ローカル計測・drift 検知・status 生成/送信
  client_repair.py  修復計画・排他ロック・退避付き適用

設定は agent.env 方式（tools/agent.env.example 参照）。実トークンは
この repo に書かず、環境変数か agent.env（mode 600、repo 外）か
トークンファイルで渡す。トークン値は出力・ログに一切出さない。

使い方:
  client.py check    # desired 取得→計測→照合。JSON を表示。乖離ありで exit 2
  client.py report   # check + POST /v1/status（--dry-run で表示のみ）
  client.py repair   # 修復計画を表示（--apply で実施）
共通オプション: --env-file PATH --agent NAME --api-base URL --repo PATH
                --deploy-repo PATH --home PATH --timeout SEC
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from client_core import *  # noqa: F401,F403
from client_core import (  # noqa: E402
    ClientError,
    Config,
    fetch_desired,
    load_config,
)
from client_measure import *  # noqa: F401,F403
from client_measure import (  # noqa: E402
    build_status,
    classify_core,
    core_source_sizes,
    detect_drift,
    measure_local,
    report_status,
)
from ingest_keys import INGEST_HOME_KEYS  # noqa: E402
from client_repair import *  # noqa: F401,F403
from client_repair import (  # noqa: E402
    apply_repairs,
    client_lock,
    plan_repairs,
)

# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def run_check(cfg: Config) -> tuple[dict, dict, list[dict]]:
    if not cfg.agent:
        raise ClientError("agent not configured (MUSE_BRAIN_AGENT)")
    desired, source = fetch_desired(cfg)
    if desired["agent"] != cfg.agent:
        raise ClientError(
            f"desired agent mismatch: desired={desired['agent']} config={cfg.agent}")
    measured = measure_local(cfg, desired)
    expected_sizes = core_source_sizes(cfg.deploy_repo, desired)
    drifts, home_ahead = classify_core(
        desired, measured, INGEST_HOME_KEYS, expected_sizes)
    status = build_status(cfg, desired, source, measured, drifts, home_ahead)
    return desired, status, drifts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="muse-brain thin client")
    parser.add_argument("command", choices=["check", "report", "repair"])
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--api-base", default=None)
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--deploy-repo", type=Path, default=None)
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true",
                        help="report: 送信せず表示のみ / repair: 既定動作")
    parser.add_argument("--apply", action="store_true",
                        help="repair: 実際に修復を実施する（既定は dry-run）")
    parser.add_argument("--backup-dir", type=Path, default=None,
                        help="repair: 上書き前に既存ファイルを退避するディレクトリ")
    args = parser.parse_args(argv)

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

        desired, status, drifts = run_check(cfg)

        if args.command == "check":
            print(json.dumps(status, ensure_ascii=False, indent=2))
            return 0 if not drifts else 2
        if args.command == "report":
            result = report_status(cfg, status, dry_run=args.dry_run)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if not drifts else 2
        # repair
        if args.apply and not args.dry_run:
            with client_lock(cfg):
                actions = plan_repairs(cfg, desired, drifts)
                results = apply_repairs(actions, backup_dir=args.backup_dir)
                # 修復後に再計測して結果を報告する
                _, status_after, drifts_after = run_check(cfg)
            print(json.dumps({"dry_run": False, "actions": results,
                              "conformance_after": status_after["conformance"],
                              "drifts_after": drifts_after},
                             ensure_ascii=False, indent=2))
            return 0 if not drifts_after else 2
        actions = plan_repairs(cfg, desired, drifts)
        print(json.dumps({"dry_run": True,
                          "actions": [a.to_dict() for a in actions]},
                         ensure_ascii=False, indent=2))
        return 0 if not drifts else 2
    except ClientError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
