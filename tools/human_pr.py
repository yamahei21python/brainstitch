"""human_pr（DESIGN §5.9/§6.10）。human 編集を App 名義 review PR にする。

PR author=App なので human が CODEOWNERS として approve できる
（自己承認デッドロック回避）。helper は approve/merge しない。
鍵が無い場合は dry-run に落ちる。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import new_ulid  # noqa: E402
from gate import evaluate_merge, load_human_login  # noqa: E402
from github_app import GitHubApp  # noqa: E402
from validate import validate_repo  # noqa: E402


def _git(repo: Path, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=check)


def human_pr(repo: Path, title: str, agent: str = "example-agent",
             dry_run: bool = False) -> dict:
    app = GitHubApp(agent, dry_run=dry_run)
    branch = f"review/human/{new_ulid()}"
    vres = validate_repo(repo, agent=agent)
    head = _git(repo, "rev-parse", "HEAD", check=False).stdout.strip()
    diff = _git(repo, "diff", "--name-only", "origin/main...HEAD", check=False)
    paths = diff.stdout.split() if diff.returncode == 0 else []
    # App側ゲート（docs/gate.md）: 作成時点では人間 approve が無いので
    # 保護パス含みなら mergeable=False が正常。判定結果を表示する。
    gate = evaluate_merge(paths, reviews=[], head_sha=head,
                          checks=[{"name": "validate",
                                   "conclusion": "success" if not vres.errors else "failure"}],
                          human_login=load_human_login(repo))
    plan = {"branch": branch, "title": title, "dry_run": dry_run or app.dry_run,
            "validate_errors": vres.errors, "approve": False, "merge": False,
            "gate": gate}
    if vres.errors:
        plan["action"] = "validate-failed"
        return plan
    if plan["dry_run"]:
        plan["action"] = "dry-run (push/PR作成なし)"
        return plan
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "push", "origin", f"{head}:refs/heads/{branch}")
    app.create_check_run(head)
    pr = app.create_pr(branch, title,
                       "human 編集（App 名義 PR）。CODEOWNERS の approve 待ち。",
                       labels=["needs-human"])
    plan["action"] = "pr-created"
    plan["pr"] = pr
    return plan


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="human 編集を App 名義 PR 化")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--title", required=True)
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    result = human_pr(Path(args.repo), args.title, args.agent, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, default=str, indent=1))
    return 1 if result.get("validate_errors") else 0


if __name__ == "__main__":
    raise SystemExit(main())
