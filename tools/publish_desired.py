#!/usr/bin/env python3
"""desired state を生成し、ローカル desired/ へ書き出す。

決定論・冪等。desired は git（deploy clone）からローカル生成が正本。
KV 配布（旧 --kv / --kv-blobs / --prune-blobs）は廃止した。秘密は扱わない
（desired は hash 一覧）。

使い方:
  python3 tools/publish_desired.py --repo . --all
  python3 tools/publish_desired.py --repo . --agent example-agent --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write  # noqa: E402
import desired_state  # noqa: E402

DEFAULT_OUT_DIR = "desired"


def discover_agents(repo: Path) -> list[str]:
    base = Path(repo) / "agents"
    if not base.is_dir():
        return []
    return sorted(
        p.name for p in base.iterdir()
        if p.is_dir() and not p.name.startswith(".")
        and desired_state.AGENT_RE.match(p.name))


def publish(repo: Path, agents: list[str], out_dir: Path | None = None,
            dry_run: bool = False, render: bool = True,
            allow_dirty: bool = False) -> dict:
    repo = Path(repo)
    if not agents:
        return {"agents": [], "note": "no agents under agents/"}
    results = []
    for agent in agents:
        state = desired_state.build_desired_state(
            repo, agent, render_build=render)
        if state.get("dirty") and not allow_dirty:
            raise ValueError(
                f"worktree is dirty for {agent}; commit first or use --allow-dirty")
        text = json.dumps(state, ensure_ascii=False, indent=1) + "\n"
        actions = []
        if out_dir is not None:
            path = Path(out_dir) / f"{agent}.json"
            if dry_run:
                actions.append({"action": "local", "path": str(path),
                                "dry_run": True})
            else:
                atomic_write(path, text.encode())
                actions.append({"action": "local", "path": str(path)})
        results.append({
            "agent": agent, "commit": state["commit"],
            "dirty": state["dirty"], "hooks": len(state["hooks"]),
            "scripts": len(state["scripts"]),
            "core_files": len(state["core_files"]), "actions": actions,
        })
    return {"agents": results}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="desired state ローカル生成")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", action="append", default=[],
                    help="対象 agent（複数可）")
    ap.add_argument("--all", action="store_true",
                    help="repo/agents/* をすべて対象にする")
    ap.add_argument("--out-dir", default=None,
                    help=f"ローカル出力先（既定: <repo>/{DEFAULT_OUT_DIR}）")
    ap.add_argument("--no-local", action="store_true",
                    help="ローカルファイルへ書かない")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="dirty worktree でも生成する（既定は拒否）")
    args = ap.parse_args(argv)

    repo = Path(args.repo)
    agents = list(args.agent)
    if args.all:
        agents += discover_agents(repo)
    agents = sorted(dict.fromkeys(agents))
    if args.all and not agents:
        print(json.dumps({"error": "no agents under agents/"},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    out_dir = None if args.no_local else Path(
        args.out_dir if args.out_dir is not None else repo / DEFAULT_OUT_DIR)
    try:
        result = publish(repo, agents, out_dir=out_dir, dry_run=args.dry_run,
                         render=not args.no_render,
                         allow_dirty=args.allow_dirty)
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
