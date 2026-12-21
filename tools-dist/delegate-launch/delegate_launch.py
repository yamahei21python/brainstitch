#!/usr/bin/env python3
"""delegate_launch.py — 起動して「本当に生きているか」を判定してから返すランチャー。

背景: 委任した実行が起動直後に落ちているのに「実行中」と報告してしまう失敗が
2026-11-04 に3回起きた（pgrep の自己マッチで監視が空振り×2、起動引数ミスで
即死×1）。対策として、委任系の長時間コマンドは必ずこのランチャー経由で起動し、
猶予時間後の生存確認とログ検査の「判定」が出るまで「実行中」と報告しない。

使い方:
  delegate_launch.py --log <logpath> [--grace 25] [--cwd <dir>] -- <cmd...>

判定 (stdout に JSON 1行 + 人間向け1行、<log>.verdict.json にも保存):
  alive              プロセス生存中。タスクボード/監視への登録はコマンド側の責務
  alive_with_errors  生存中だが新規ログに Traceback がある（警告）
  completed          猶予内に終了コード0で完了
  dead               猶予内に異常終了（末尾ログを判定に含める）
終了コード: alive/completed=0, alive_with_errors=1, dead=2
"""
import argparse, json, os, subprocess, sys, time

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--grace", type=int, default=25)
    ap.add_argument("--cwd", default=None)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd[1:] if args.cmd and args.cmd[0] == "--" else args.cmd
    if not cmd:
        print(json.dumps({"status": "usage_error", "error": "no command"}))
        return 2
    log_path = os.path.abspath(args.log)
    os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
    pre_size = os.path.getsize(log_path) if os.path.exists(log_path) else 0
    logf = open(log_path, "ab")
    proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, cwd=args.cwd,
                            start_new_session=True)
    time.sleep(args.grace)
    rc = proc.poll()
    new_text = ""
    try:
        with open(log_path, "rb") as f:
            f.seek(pre_size)
            new_text = f.read().decode("utf-8", errors="replace")
    except OSError:
        pass
    tail = new_text[-1500:]
    has_traceback = "Traceback (most recent call last)" in new_text
    if rc is None:
        status = "alive_with_errors" if has_traceback else "alive"
        code = 1 if has_traceback else 0
    elif rc == 0:
        status, code = "completed", 0
    else:
        status, code = "dead", 2
    verdict = {"status": status, "pid": proc.pid, "exit_code": rc,
               "grace_s": args.grace, "log": log_path,
               "command": cmd[:3], "tail": tail if status in ("dead", "alive_with_errors") else tail[-300:]}
    with open(log_path + ".verdict.json", "w", encoding="utf-8") as f:
        json.dump(verdict, f, ensure_ascii=False, indent=1)
    print(json.dumps(verdict, ensure_ascii=False))
    print(f"VERDICT: {status} pid={proc.pid} exit={rc} log={log_path}")
    return code

if __name__ == "__main__":
    sys.exit(main())
