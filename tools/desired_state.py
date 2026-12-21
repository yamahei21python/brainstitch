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
    "core_files": [{"key": "<repo相対パス>", "sha256": "<sha256>",
                    "method": "copy"}, ...]
  }

core_files は build 生成物（link.py render の出力。hot-manifest は
generated_at を含み毎回変わるため除外）と、実在するコアファイル正本
（AGENTS.md / USER.md / ownership.yaml / config/*.yaml /
agents/<agent> 配下の固定パス正本）。
tools/*.py は載せない（clone の commit sha で固定されるため）。
scripts は各 agent がローカルへ導入する配布スクリプト
（tools-dist/hooks 配下の .sh/.py）が対象。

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
# コアファイル正本（実在するものだけ載せる）
CORE_SOURCE_RELS = ["AGENTS.md", "USER.md", "ownership.yaml"]
AGENT_CORE_RELS = [
    "AGENTS.overlay.md", "SOUL.md", "IDENTITY.md", "TOOLS.md", "USER.md",
    "config/skills.yaml",
]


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

    core_hashes: dict[str, str] = {}
    # build 生成物（render してから hash。manifest は時刻入りで除外）
    if render_build:
        from link import render
        manifest = render(repo, agent)
        build_names = sorted(manifest.get("files") or {})
    else:
        build_dir = repo / "build"
        build_names = sorted(
            p.name for p in build_dir.glob(f"*.{agent}.md")
            if p.is_file()) if build_dir.is_dir() else []
    for name in build_names:
        rel = f"build/{name}"
        digest = sha256_file(repo / rel)
        if digest:
            core_hashes[rel] = digest
    # コアファイル正本（実在分のみ）
    source_rels = list(CORE_SOURCE_RELS)
    config_dir = repo / "config"
    if config_dir.is_dir():
        source_rels += [f"config/{p.name}"
                        for p in sorted(config_dir.glob("*.yaml"))]
    source_rels += [f"agents/{agent}/{rel}" for rel in AGENT_CORE_RELS]
    for rel in source_rels:
        digest = sha256_file(repo / rel)
        if digest:
            core_hashes[rel] = digest

    core_files = [{"key": rel, "sha256": digest, "method": "copy"}
                  for rel, digest in sorted(core_hashes.items())]
    commit, dirty = commit_and_dirty(repo)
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
    ap.add_argument("--agent", default="MacMuse")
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
