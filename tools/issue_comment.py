#!/usr/bin/env python3
"""Issue 返信 CLI（muse同士の委託経路 Issue+PR の報告用）。

各 agent の GitHub App（tools/github_app.py）で対象 Issue にコメントを
投稿する。App ID / installation ID は環境変数
（MUSE_BRAIN_APP_ID / MUSE_BRAIN_INSTALLATION_ID）を優先し、無ければ
config/hosts.yaml の agent 行から読む。鍵が無い等で App が dry-run に
落ちる場合は、投稿したふりをせずエラーで終了する（--dry-run 明示時のみ
計画表示）。

使い方:
  issue_comment.py --agent example-agent --issue 10 --body '完了: ...'
  issue_comment.py --agent example-agent --issue 10 --body-file report.md
  printf '完了: ...\n' | issue_comment.py --agent example-agent --issue 10
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import load_yaml  # noqa: E402
from github_app import GitHubApp  # noqa: E402

# GitHub のコメント本文上限（文字数）
MAX_BODY_CHARS = 65536


def resolve_app_ids(repo: Path, agent: str) -> tuple[str | None, str | None]:
    """App ID / installation ID を env 優先、次に config/hosts.yaml から得る。"""
    app_id = os.environ.get("MUSE_BRAIN_APP_ID")
    installation_id = os.environ.get("MUSE_BRAIN_INSTALLATION_ID")
    if app_id and installation_id:
        return app_id, installation_id
    try:
        data = load_yaml(repo / "config" / "hosts.yaml") or {}
    except Exception:
        data = {}
    for host in data.get("hosts") or []:
        if isinstance(host, dict) and host.get("agent") == agent:
            app_id = app_id or (str(host["app_id"])
                                if host.get("app_id") else None)
            installation_id = installation_id or (
                str(host["installation_id"])
                if host.get("installation_id") else None)
            break
    return app_id, installation_id


def validate_body(body: str) -> str:
    if not body or not body.strip():
        raise ValueError("comment body is empty")
    if len(body) > MAX_BODY_CHARS:
        raise ValueError(
            f"comment body too long: {len(body)} > {MAX_BODY_CHARS} chars")
    return body


def post_comment(app, issue: int, body: str) -> dict:
    """App token で Issue にコメントを投稿し、結果 dict を返す。"""
    if issue <= 0:
        raise ValueError(f"invalid issue number: {issue}")
    validate_body(body)
    if getattr(app, "dry_run", False):
        raise RuntimeError(
            "GitHub App is in dry-run (key/app_id/installation_id/repo_slug "
            "missing); comment was NOT posted. Use --dry-run for a plan.")
    created = app.api(
        "POST", f"/repos/{app.repo_slug}/issues/{issue}/comments",
        {"body": body}) or {}
    return {
        "action": "created",
        "agent": app.agent,
        "issue": issue,
        "comment_id": created.get("id"),
        "url": created.get("html_url"),
        "author": (created.get("user") or {}).get("login"),
    }


def plan(app, issue: int, body: str) -> dict:
    """--dry-run 用の計画（本文そのものは出さず、長さと hash のみ）。"""
    if issue <= 0:
        raise ValueError(f"invalid issue number: {issue}")
    validate_body(body)
    return {
        "action": "dry-run",
        "agent": app.agent,
        "repo_slug": app.repo_slug,
        "issue": issue,
        "body_chars": len(body),
        "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "app_dry_run": bool(getattr(app, "dry_run", False)),
    }


def read_body(args) -> str:
    if args.body is not None:
        return args.body
    if args.body_file and args.body_file != "-":
        return Path(args.body_file).expanduser().read_text(encoding="utf-8")
    if sys.stdin.isatty():
        raise ValueError(
            "no body given: use --body, --body-file, or pipe via stdin")
    return sys.stdin.read()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="muse-brain issue comment")
    ap.add_argument("--repo", default=".",
                    help="muse-brain clone path (config/hosts.yaml, "
                         "config/brain.yaml の探索先)")
    ap.add_argument("--agent", default=os.environ.get("MUSE_BRAIN_AGENT"),
                    help="投稿する agent 名（省略時は MUSE_BRAIN_AGENT）")
    ap.add_argument("--issue", type=int, required=True,
                    help="コメント先 Issue 番号")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--body", help="コメント本文")
    src.add_argument("--body-file",
                     help="コメント本文ファイル（'-' で stdin）")
    ap.add_argument("--dry-run", action="store_true",
                    help="投稿せず計画だけ JSON で出す")
    args = ap.parse_args(argv)
    if not args.agent:
        ap.error("--agent is required (or set MUSE_BRAIN_AGENT)")
    repo = Path(args.repo).expanduser()
    os.environ.setdefault("MUSE_BRAIN_REPO", str(repo))
    try:
        body = read_body(args)
        app_id, installation_id = resolve_app_ids(repo, args.agent)
        app = GitHubApp(args.agent, app_id=app_id,
                        installation_id=installation_id)
        result = plan(app, args.issue, body) if args.dry_run \
            else post_comment(app, args.issue, body)
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"action": "error", "error": str(exc)},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        print(json.dumps({"action": "error",
                          "error": f"GitHub API HTTP {exc.code}: {detail}"},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(json.dumps({"action": "error",
                          "error": f"GitHub API unreachable: {exc.reason}"},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
