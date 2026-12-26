"""pull_watcher（DESIGN §5.6）。5分毎 reconcile → render。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import default_state_dir, repo_lock  # noqa: E402
from link import heal, render  # noqa: E402
from repo_sync import reconcile  # noqa: E402


def run_once(repo: Path, home: Path, agent: str = "example-agent",
             dry_run: bool = False, state_dir: Path | None = None,
             deploy: bool | None = None) -> dict:
    from repo_paths import is_deploy_clone
    state_dir = state_dir or default_state_dir()
    if deploy is None:
        deploy = is_deploy_clone(repo)
    with repo_lock(state_dir / "muse-repo.lock") as locked:
        if locked is None:
            return {"action": "skip-locked"}
        rec = reconcile(repo, dry_run=dry_run, deploy=deploy)
        if rec.get("action") == "deploy-dirty":
            return {"action": "pull-blocked", "reconcile": rec}
        manifest = render(repo, agent) if not dry_run else None
        return {"action": "pull-done", "reconcile": rec,
                "render_total_bytes": (manifest or {}).get("total_bytes")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="pull watcher")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    ap.add_argument("--deploy", action="store_true",
                    help="deploy clone として origin/main へ追従する")
    args = ap.parse_args(argv)
    while True:
        print(json.dumps(run_once(Path(args.repo), Path(args.home),
                                  args.agent, dry_run=args.dry_run,
                                  deploy=True if args.deploy else None),
                         ensure_ascii=False, default=str))
        if not args.watch:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
