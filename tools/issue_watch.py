#!/usr/bin/env python3
"""issue-watch: GitHub Issue の新規コメント検知（決定論、LLMなし）。

muse同士の委託経路（Issue+PR）を能動確認するための検知器。
App token で対象 Issue のコメントを取得し、状態ファイルの既読
（last_comment_id）より新しいものがあれば JSON で返し、hook が
agent を wake する。初回は現在の最新を既読として記録するだけで
遡って wake しない。自 agent の bot コメントは自己起床防止のため除外。
新規コメントは本文（上限付き）を結果に含め、hook の wake payload 経由で
agent に渡す。agent は Issue を開かずに依頼内容を読んで対応できる。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from github_app import GitHubApp, app_name_for  # noqa: E402

STATE_FILE = "issue-watch-state.json"
PREVIEW_CHARS = 200
# wake payload に含める本文の上限（1コメントあたり）。超えた分は
# body_truncated=true とし、agent が url で全文を確認する。
BODY_CHARS = 4000
ERROR_WAKE_THRESHOLD = 3


def load_state(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / STATE_FILE).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def save_state(state_dir: Path, state: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / (STATE_FILE + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, state_dir / STATE_FILE)


def _is_self(author: str, agent: str) -> bool:
    bot = app_name_for(agent)
    return bool(bot) and author in (bot, f"{bot}[bot]")


def check(app, agent: str, issues: list[int], state_dir: Path) -> dict:
    """対象 Issue の新規コメントを検知し、既読を更新して結果を返す。"""
    result: dict = {"agent": agent, "issues": issues, "new_comments": [],
                    "initialized": [], "needs_agent": False}
    if getattr(app, "dry_run", False):
        result["action"] = "skip-no-app"
        return result
    state = load_state(state_dir)
    errors = int(state.get("_consecutive_errors", 0))
    try:
        for number in issues:
            comments = app.api(
                "GET",
                f"/repos/{app.repo_slug}/issues/{number}/comments"
                "?per_page=100&sort=created&direction=desc") or []
            latest_id = max((c.get("id", 0) for c in comments), default=0)
            entry = state.get(str(number))
            if entry is None:
                # 初回: 既読を記録するだけ。過去コメントで wake しない。
                state[str(number)] = {"last_comment_id": latest_id}
                result["initialized"].append(number)
                continue
            last_id = int(entry.get("last_comment_id", 0))
            for c in sorted(comments, key=lambda x: x.get("id", 0)):
                if c.get("id", 0) <= last_id:
                    continue
                author = (c.get("user") or {}).get("login", "")
                if _is_self(author, agent):
                    continue
                body = c.get("body") or ""
                result["new_comments"].append({
                    "issue": number,
                    "id": c.get("id"),
                    "author": author,
                    "created_at": c.get("created_at"),
                    "url": c.get("html_url"),
                    "preview": body[:PREVIEW_CHARS],
                    "body": body[:BODY_CHARS],
                    "body_truncated": len(body) > BODY_CHARS,
                })
            if latest_id > last_id:
                state[str(number)] = {"last_comment_id": latest_id}
    except Exception as exc:  # API 障害は次 poll で再試行、連続失敗のみ wake
        errors += 1
        state["_consecutive_errors"] = errors
        save_state(state_dir, state)
        result["error"] = f"{type(exc).__name__}: {exc}"[:300]
        result["consecutive_errors"] = errors
        result["needs_agent"] = errors >= ERROR_WAKE_THRESHOLD
        return result
    state["_consecutive_errors"] = 0
    save_state(state_dir, state)
    result["needs_agent"] = bool(result["new_comments"])
    return result


def parse_issues(raw: str) -> list[int]:
    return [int(x) for x in raw.replace(",", " ").split() if x.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description="muse-brain issue watch")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--issues",
                    default=os.environ.get("MUSE_BRAIN_WATCH_ISSUES", "10"))
    ap.add_argument("--state-dir",
                    default=str(Path.home() / "hooks/state"
                                / "muse-brain-issue-watch"))
    args = ap.parse_args()
    if args.repo:
        os.environ.setdefault("MUSE_BRAIN_REPO", args.repo)
    app = GitHubApp(args.agent)
    print(json.dumps(check(app, args.agent, parse_issues(args.issues),
                           Path(args.state_dir).expanduser()),
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
