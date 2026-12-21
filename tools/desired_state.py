#!/usr/bin/env python3
"""desired state 生成（#74 フェーズ1、決定論）。

repo の現在状態から、agent が収束すべき姿を sha256 hash 一覧 JSON として
生成する。存在しないファイルは捏造せず、実在するものだけを載せる。

出力 schema（schema: 1）:
  {
    "schema": 1,
    "agent": "<agent名>",
    "commit": "<HEAD commit sha、git repo でなければ null>",
    "dirty": true/false/null（worktree に未commit変更があるか。
             commit sha と hash 一覧の対応がずれる場合の明示用）,
    "hooks": [config/hooks.yaml 由来。id/execution/centralized/poll_sec/
              script/script_path/script_sha256/monitored_by_heartbeat/
              wake_summary],
    "scripts": [{"path": "tools-dist/hooks/<配布スクリプト>",
                 "sha256": "<sha256>"}, ...],
    "core_files": [{"key": "<home相対の固定パス>", "sha256": "<sha256>",
                    "method": "symlink|copy|hot",
                    "source": "<repo相対の生成元>",
                    "enabled": true/false}, ...]
  }

core_files は link.fixed_path_map の固定パス対応表（home 相対キー）を
正とし、生成元（build 生成物または agents/<agent> 配下の正本）が実在する
ものだけを載せる。method は config/modes.yaml の同期方式から導く
（symlink / content-sync→copy / hot）。source はクライアントの自動修復が
参照する repo 相対の生成元パス。
tools/*.py は載せない（clone の commit sha で固定されるため）。
scripts は各 agent がローカルへ導入する配布スクリプト
（tools-dist/hooks 配下の .sh/.py）が対象。
commit は必須（git repo で HEAD が取れない場合はエラー）。

生成時刻は載せない（同じ入力で同じ出力になる決定論を優先。時刻は
commit sha が担う）。既定では render を実行するため repo/build/ を書く
（build/ は gitignore 対象で追跡ファイルは変更しない）。
--no-render 指定時は既存 build/ の実在ファイルだけを載せる。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, sha256_file  # noqa: E402
from hooks_config import load_hooks  # noqa: E402

SCHEMA = 1
AGENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
SCRIPTS_DIR_REL = "tools-dist/hooks"
# link.load_sync_modes の method → desired/status の method 表記
_METHOD_MAP = {"symlink": "symlink", "content-sync": "copy", "hot": "hot"}


def _git(repo: Path, *args: str) -> str | None:
    result = subprocess.run(["git", "-C", str(repo), *args],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def commit_and_dirty(repo: Path) -> tuple[str | None, bool | None]:
    commit = _git(repo, "rev-parse", "HEAD")
    if not commit:
        return None, None
    status = _git(repo, "status", "--porcelain")
    return commit, bool(status)


def build_desired_state(repo: Path, agent: str,
                        render_build: bool = True) -> dict:
    repo = Path(repo)
    if not AGENT_RE.match(agent):
        raise ValueError(f"invalid agent name: {agent!r}")
    if not (repo / "agents" / agent).is_dir():
        raise ValueError(f"unknown agent (agents/{agent} not found): {agent}")
    hooks, errors = load_hooks(repo)
    if errors:
        raise ValueError("; ".join(errors))

    hook_rows = []
    for h in hooks:
        script_rel = f"{SCRIPTS_DIR_REL}/{h['script']}"
        hook_rows.append({
            "id": h["id"],
            "execution": h.get("execution", "local"),
            "centralized": bool(h.get("centralized", False)),
            "poll_sec": h["poll_sec"],
            "script": h["script"],
            "script_path": script_rel,
            "script_sha256": sha256_file(repo / script_rel),
            "monitored_by_heartbeat": h["monitored_by_heartbeat"],
            "wake_summary": h["wake_summary"],
        })

    scripts: list[dict] = []
    scripts_dir = repo / SCRIPTS_DIR_REL
    if scripts_dir.is_dir():
        for path in sorted(scripts_dir.iterdir()):
            if path.is_file() and path.suffix in (".sh", ".py"):
                rel = path.relative_to(repo).as_posix()
                scripts.append({"path": rel, "sha256": sha256_file(path)})

    from link import (SYNC_KEYS, _content_source, fixed_path_map,
                      load_sync_modes, render)
    if render_build:
        render(repo, agent)
    modes = load_sync_modes(repo, agent)
    home_root = Path("/")
    core_files: list[dict] = []
    for entry in fixed_path_map(repo, home_root, agent):
        key = entry["fixed"].relative_to(home_root).as_posix()
        sync_key = SYNC_KEYS.get(key)
        target = (_content_source(repo, agent, entry, sync_key)
                  if sync_key else entry["target"])
        digest = sha256_file(target)
        if not digest:
            continue  # 実在しない生成元は捏造しない
        mode = modes.get(sync_key or "") or {}
        method = _METHOD_MAP.get(mode.get("method"), "copy")
        try:
            source = target.relative_to(repo).as_posix()
        except ValueError:
            source = None
        row = {"key": key, "sha256": digest, "method": method,
               "enabled": bool(mode.get("enabled", True))}
        if source is not None:
            row["source"] = source
        core_files.append(row)
    core_files.sort(key=lambda r: r["key"])
    commit, dirty = commit_and_dirty(repo)
    if not commit:
        raise ValueError("repo is not a git repository with HEAD "
                         "(desired.commit is required; use git init + commit)")
    return {
        "schema": SCHEMA,
        "agent": agent,
        "commit": commit,
        "dirty": dirty,
        "hooks": hook_rows,
        "scripts": scripts,
        "core_files": core_files,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="desired state（sha256 hash一覧）生成")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--out", default="-",
                    help="出力先 JSON パス（既定 '-' は stdout）")
    ap.add_argument("--no-render", action="store_true",
                    help="build を再生成せず既存 build/ の実在分だけ載せる")
    args = ap.parse_args(argv)
    try:
        state = build_desired_state(Path(args.repo), args.agent,
                                    render_build=not args.no_render)
    except ValueError as e:
        print(f"desired_state: {e}", file=sys.stderr)
        return 1
    text = json.dumps(state, ensure_ascii=False, indent=1, sort_keys=False)
    if args.out == "-":
        print(text)
    else:
        out = Path(args.out)
        atomic_write(out, (text + "\n").encode())
        print(json.dumps(
            {"out": str(out), "agent": state["agent"],
             "commit": state["commit"], "dirty": state["dirty"],
             "hooks": len(state["hooks"]),
             "scripts": len(state["scripts"]),
             "core_files": len(state["core_files"])},
            ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
