#!/usr/bin/env python3
"""Workers 同期 API の admin CLI（agent トークン発行・無効化・集計）。

平文トークンは発行応答でのみ受け取り、--out 指定時は mode 600 で
ファイル保存して画面に出さない。admin トークンはファイル/env から読み、
値は出力・ログに出さない。

使い方:
  worker_admin.py issue --agent example-agent --out ~/.config/brainstitch/example-agent.token
  worker_admin.py list
  worker_admin.py revoke --agent example-agent
  worker_admin.py summary [--stale-sec 3600]
  worker_admin.py events [--limit 50]
共通: --api-base URL / --token-file PATH（既定 env MUSE_BRAIN_API_BASE /
MUSE_BRAIN_ADMIN_TOKEN_FILE / ~/.config/brainstitch/admin.token）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_api import sign_headers  # noqa: E402

DEFAULT_API_BASE = "https://brainstitch-sync.yamahei21python.workers.dev"


class AdminError(Exception):
    pass


def _default_token_file() -> Path:
    env = os.environ.get("MUSE_BRAIN_ADMIN_TOKEN_FILE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".config" / "brainstitch" / "admin.token"


def load_token(token_file: Path | None) -> str:
    path = token_file or _default_token_file()
    if not path.is_file():
        raise AdminError(f"admin token file not found: {path}")
    token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise AdminError(f"admin token file is empty: {path}")
    return token


def api_request(api_base: str, method: str, path: str, token: str,
                payload: dict | None = None,
                timeout: float = 15.0) -> dict:
    url = api_base.rstrip("/") + path
    data = None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "brainstitch-worker-admin/0.1",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    headers.update(sign_headers(method, url, data, token))
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise AdminError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise AdminError(f"request failed: {exc.reason}") from exc
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
    except ValueError as exc:
        raise AdminError("response is not JSON") from exc
    if not isinstance(parsed, dict):
        raise AdminError("response is not a JSON object")
    return parsed


def issue(api_base: str, token: str, agent: str,
          out: Path | None = None, timeout: float = 15.0) -> dict:
    result = api_request(api_base, "POST", "/v1/admin/agents", token,
                         {"agent": agent}, timeout=timeout)
    plain = result.get("token")
    if out is not None:
        if not isinstance(plain, str) or not plain:
            raise AdminError("response missing token")
        out = Path(out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fd = -1
                fh.write(plain + "\n")
        finally:
            if fd >= 0:
                os.close(fd)
        return {"agent": result.get("agent"), "created_at":
                result.get("created_at"), "token_saved_to": str(out)}
    return result


def summary(api_base: str, token: str, stale_sec: int | None = None,
            now: datetime | None = None,
            timeout: float = 15.0) -> dict:
    result = api_request(api_base, "GET", "/v1/admin/summary", token,
                         timeout=timeout)
    rows = result.get("agents") or []
    if stale_sec is not None:
        now = now or datetime.now(timezone.utc)
        for row in rows:
            received = row.get("received_at")
            stale = True
            if isinstance(received, str) and received:
                try:
                    ts = datetime.fromisoformat(
                        received.replace("Z", "+00:00"))
                    stale = (now - ts).total_seconds() > stale_sec
                except ValueError:
                    stale = True
            row["stale"] = stale
            row["stale_threshold_sec"] = stale_sec
    result["agents"] = rows
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Workers 同期 API admin CLI")
    ap.add_argument("--api-base",
                    default=os.environ.get("MUSE_BRAIN_API_BASE",
                                           DEFAULT_API_BASE))
    ap.add_argument("--token-file", type=Path, default=None)
    ap.add_argument("--timeout", type=float, default=15.0)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_issue = sub.add_parser("issue", help="agent token 発行/rotate")
    p_issue.add_argument("--agent", required=True)
    p_issue.add_argument("--out", type=Path, default=None,
                         help="平文トークンの保存先（mode 600）")

    sub.add_parser("list", help="登録 agent 一覧")

    p_revoke = sub.add_parser("revoke", help="agent token 無効化")
    p_revoke.add_argument("--agent", required=True)

    p_summary = sub.add_parser("summary", help="agent 別 conformance 集計")
    p_summary.add_argument("--stale-sec", type=int, default=None)
    p_summary.add_argument("--fail-on-problems", action="store_true",
                           help="drift/unknown/stale があれば exit 1")

    p_events = sub.add_parser("events", help="admin 操作の監査ログ")
    p_events.add_argument("--limit", type=int, default=50)

    args = ap.parse_args(argv)
    try:
        token = load_token(args.token_file)
        if args.cmd == "issue":
            out = issue(args.api_base, token, args.agent, args.out,
                        timeout=args.timeout)
        elif args.cmd == "list":
            out = api_request(args.api_base, "GET", "/v1/admin/agents",
                              token, timeout=args.timeout)
        elif args.cmd == "revoke":
            q = urllib.parse.urlencode({"agent": args.agent})
            out = api_request(args.api_base, "DELETE",
                              f"/v1/admin/agents?{q}", token,
                              timeout=args.timeout)
        elif args.cmd == "events":
            q = urllib.parse.urlencode({"limit": args.limit})
            out = api_request(args.api_base, "GET",
                              f"/v1/admin/events?{q}", token,
                              timeout=args.timeout)
        else:
            out = summary(args.api_base, token, stale_sec=args.stale_sec,
                          timeout=args.timeout)
    except AdminError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if args.cmd == "summary" and args.fail_on_problems:
        rows = out.get("agents") or []
        problems = [
            r for r in rows
            if not r.get("disabled") and (
                r.get("conformance") != "ok" or r.get("stale") is True)
        ]
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
