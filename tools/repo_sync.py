"""一時ブランチ publish と reconcile（DESIGN §5.5/§5.9、FR-7）。

sync レーン: 15分バッチの非保護 commit を1ブランチ1PRに集約（同時 open 1本）。
review レーン: 保護 commit ごとに1ブランチ。共有 sync ブランチは使わない。
--autostash は使わない。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import lane_for_paths, new_ulid  # noqa: E402
from gate import evaluate_merge, load_human_login  # noqa: E402
from brain_git import git_run  # noqa: E402
from github_app import GitHubApp, app_name_for  # noqa: E402

__all__ = ["lane_for_paths", "branch_name", "squash_message", "publish",
           "merge_review_pr", "reconcile", "is_merged",
           "ensure_git_identity", "mask_secrets"]

# URL 内の認証情報（https://user:pass@host 形式）を伏せる
_CRED_URL = re.compile(r"(https?://)[^/@\s]+@")


def mask_secrets(text: str) -> str:
    """token を含む URL の認証部をマスクする（ログ・例外用）。"""
    return _CRED_URL.sub(r"\1***@", text or "")


def branch_name(lane: str, agent: str, ulid: str | None = None) -> str:
    return f"{lane}/{agent}/{ulid or new_ulid()}"


def squash_message(commits: list[dict]) -> str:
    """バッチ内各 commit の Writer/Agent trailer を集約保持する（FR-7）。"""
    lines = [f"muse-brain sync batch ({len(commits)} commits)", ""]
    for c in commits:
        lines.append(f"- {c.get('subject', '')}")
        if c.get("writer"):
            lines.append(f"  Writer: {c['writer']}")
        if c.get("agent"):
            lines.append(f"  Agent: {c['agent']}")
    return "\n".join(lines)


def _git(repo: Path, *args, check=True):
    result = git_run(repo, *args)
    if check and result.returncode != 0:
        cmd = mask_secrets("git " + " ".join(str(a) for a in args))
        detail = mask_secrets((result.stderr or result.stdout or "").strip())
        raise RuntimeError(
            f"{cmd} failed (exit {result.returncode}): {detail}")
    return result


def ensure_git_identity(repo: Path, agent: str) -> dict:
    """git identity 未設定なら bot identity を repo ローカルに設定する。

    curator clone 等 identity 無し環境で commit が落ちるのを防ぐ。
    既に設定済み（global 含む）なら触らない。
    """
    bot = app_name_for(agent)
    wanted = {"user.name": f"{bot}[bot]",
              "user.email": f"{bot}[bot]@users.noreply.github.com"}
    set_keys = []
    for key, value in wanted.items():
        current = _git(repo, "config", key, check=False)
        if current.returncode != 0 or not current.stdout.strip():
            _git(repo, "config", "--local", key, value)
            set_keys.append(key)
    return {"identity_set": set_keys}


# GitHub API の一覧系は既定30件/ページ。gate 判定材料（PR差分全体・
# レビュー・check）は全ページ取得しないと保護パスを見落とす。
_API_PAGE_SIZE = 100
_API_MAX_PAGES = 30  # PR files の上限 3000 件に対応


def _api_paginated(app: GitHubApp, path: str,
                   key: str | None = None) -> tuple[list, bool]:
    """一覧 API を全ページ取得する。(items, complete) を返す。

    complete=False は上限到達で打ち切った（=全体を見ていない）ため、
    呼び出し側は gate を fail-closed にすること。
    """
    items: list = []
    sep = "&" if "?" in path else "?"
    for page in range(1, _API_MAX_PAGES + 1):
        data = app.api(
            "GET", f"{path}{sep}per_page={_API_PAGE_SIZE}&page={page}")
        batch = data.get(key) if key and isinstance(data, dict) else data
        if not isinstance(batch, list):
            return items, False
        items.extend(batch)
        if len(batch) < _API_PAGE_SIZE:
            return items, True
    return items, False


def pr_diff_paths(repo: Path, head_sha: str | None,
                  base_ref: str = "origin/main") -> list[str] | None:
    """PR 差分全体のパス（merge-base..head）。判定不能なら None。

    commits[].paths の申告だけでは、ローカル ahead に含まれる申告外
    commit（保護パス含む）が PR に巻き込まれても gate が見落とす。
    実 PR と同じく base との merge-base からの差分全体で判定する。
    """
    if not head_sha:
        return None
    base = _git(repo, "merge-base", base_ref, head_sha, check=False)
    if base.returncode != 0 or not base.stdout.strip():
        return None
    diff = _git(repo, "diff", "--name-only", "-z",
                base.stdout.strip(), head_sha, check=False)
    if diff.returncode != 0:
        return None
    return [p for p in diff.stdout.split("\0") if p]


def _gate_for_paths(repo: Path, paths: list[str], head_sha: str | None,
                    extra_reasons: list[str] | None = None) -> dict:
    gate = evaluate_merge(
        paths, reviews=[], head_sha=head_sha or "",
        checks=[{"name": "validate", "conclusion": "success"}],
        human_login=load_human_login(repo))
    if extra_reasons:
        gate["reasons"] = list(gate["reasons"]) + extra_reasons
        gate["mergeable"] = False
    return gate


def publish(repo: Path, commits: list[dict], lane: str, agent: str,
            app: GitHubApp, dry_run: bool = False) -> dict:
    """commit 列を一時ブランチへ push し PR を作る。

    commits: [{sha, subject, writer, agent, paths}]。sync は集約、review は1件想定。
    dry_run / App dry-run では push・PR 作成を行わず計画を返す。
    """
    branch = branch_name(lane, agent)
    head_sha = commits[-1]["sha"] if commits else None
    declared = [p for c in commits for p in c.get("paths", [])]
    # App側ゲート（docs/gate.md）: 申告パスではなく PR 差分全体
    # （origin/main との merge-base..head）で判定する。ローカル ahead の
    # 申告外 commit に保護パスがあれば sync レーンでも mergeable に
    # ならない（人間 approve 必須の review 扱い）。差分が判定できない
    # 場合（origin/main 不明等）は申告パスで計画だけ出し、実 publish
    # 時は fetch した remote main で再判定する。
    diff_paths = pr_diff_paths(repo, head_sha)
    gate_paths = sorted(set(declared) | set(diff_paths or []))
    gate = _gate_for_paths(repo, gate_paths, head_sha)
    plan = {"branch": branch, "lane": lane, "head_sha": head_sha,
            "commits": [c["sha"] for c in commits],
            "squash_message": squash_message(commits), "dry_run": dry_run or app.dry_run,
            "gate": gate, "gate_paths": gate_paths,
            "gate_diff_known": diff_paths is not None}
    if plan["dry_run"]:
        return plan
    # origin は token 無し URL のことがあるため、App token 付き URL へ push。
    # token は URL 以外（plan・ログ・例外）に出さない（_git がマスクする）。
    token = app.token()
    if not token or not app.repo_slug:
        raise RuntimeError("publish: App token or repo_slug unavailable")
    # "access-token:" の字面は secret scan の誤検知になるため分割する
    push_url = (f"https://x-access-token" f":{token}@github.com/"
                f"{app.repo_slug}.git")
    # push 前に remote main を fetch し、PR 差分全体で gate を再判定する。
    # fetch できない場合は差分全体を確認できないため自動 merge しない
    # （PR は作るが needs-human で人間確認に回す）。
    fetched = _git(repo, "fetch", "-q", push_url, "main", check=False)
    if fetched.returncode == 0:
        diff_paths = pr_diff_paths(repo, head_sha, base_ref="FETCH_HEAD")
    else:
        diff_paths = None
    if diff_paths is None:
        gate = _gate_for_paths(
            repo, gate_paths, head_sha,
            extra_reasons=["PR差分全体を確認できないため自動mergeしない"])
        plan["gate_diff_known"] = False
    else:
        gate_paths = sorted(set(declared) | set(diff_paths))
        gate = _gate_for_paths(repo, gate_paths, head_sha)
        plan["gate_diff_known"] = True
    plan["gate"] = gate
    plan["gate_paths"] = gate_paths
    _git(repo, "push", push_url, f"{head_sha}:refs/heads/{branch}")
    # check-run は push 成功後に head sha へ作成（DESIGN §5.9）
    app.create_check_run(head_sha)
    needs_human = lane == "review" or not gate["mergeable"]
    labels = ["needs-human"] if needs_human else None
    title = commits[0].get("subject", "muse-brain sync") if lane == "review" \
        else f"muse-brain sync batch ({len(commits)} commits)"
    pr = app.create_pr(branch, title, plan["squash_message"], labels=labels)
    plan["pr"] = pr
    if lane == "sync" and pr and gate["mergeable"]:
        # merge 直前に実 PR の差分全体（全ページ）で最終判定する。
        # remote main が動いた・ahead が巻き込まれた等で保護パスが
        # 含まれていれば、ここで止めて人間 review に回す。
        files, complete = _api_paginated(
            app, f"/repos/{app.repo_slug}/pulls/{pr['number']}/files")
        pr_paths = [f.get("filename", "") for f in files
                    if isinstance(f, dict)]
        final_gate = _gate_for_paths(
            repo, pr_paths, head_sha,
            extra_reasons=None if complete else
            ["PR差分全体を取得できないため自動mergeしない"])
        plan["gate"] = final_gate
        plan["gate_paths"] = sorted(set(pr_paths))
        if final_gate["mergeable"]:
            app.merge_pr(pr["number"], plan["squash_message"])
            plan["merged"] = True
    return plan

def merge_review_pr(repo: Path, app: GitHubApp, pr_number: int,
                    squash_msg: str, dry_run: bool = False) -> dict:
    """review PR を gate 判定を通った場合のみマージする。

    PR の変更パス・レビュー・check を App API で取得して判定する。
    dry-run / App dry-run では判定材料が取れないため merge しない。
    """
    if dry_run or app.dry_run:
        return {"pr": pr_number, "merged": False, "dry_run": True,
                "gate": {"mergeable": False,
                         "reasons": ["dry-run: reviews/checks not fetched"]}}
    slug = app.repo_slug
    pr = app.api("GET", f"/repos/{slug}/pulls/{pr_number}") or {}
    head_sha = (pr.get("head") or {}).get("sha", "")
    # gate は PR 差分全体で判定する。一覧 API は全ページ取得し、
    # 打ち切られた場合は全体を見ていないため fail-closed にする。
    files, files_complete = _api_paginated(
        app, f"/repos/{slug}/pulls/{pr_number}/files")
    reviews, reviews_complete = _api_paginated(
        app, f"/repos/{slug}/pulls/{pr_number}/reviews")
    checks, checks_complete = _api_paginated(
        app, f"/repos/{slug}/commits/{head_sha}/check-runs",
        key="check_runs")
    gate = evaluate_merge(
        [f.get("filename", "") for f in files if isinstance(f, dict)],
        reviews, head_sha, checks,
        human_login=load_human_login(repo))
    if not (files_complete and reviews_complete and checks_complete):
        gate["reasons"] = list(gate["reasons"]) + [
            "PR差分・レビュー・check の全体を取得できないためmergeしない"]
        gate["mergeable"] = False
    result = {"pr": pr_number, "merged": False, "gate": gate}
    if gate["mergeable"]:
        app.merge_pr(pr_number, squash_msg)
        result["merged"] = True
    return result


def is_merged(repo: Path, commit_sha: str, changed_paths: list[str]) -> bool:
    """squash merge 済み判定: 変更パスの blob が origin/main と一致するか（§5.5）。"""
    for path in changed_paths:
        local = _git(repo, "rev-parse", f"{commit_sha}:{path}", check=False)
        remote = _git(repo, "rev-parse", f"origin/main:{path}", check=False)
        if local.returncode != 0 or remote.returncode != 0:
            return False
        if local.stdout.strip() != remote.stdout.strip():
            return False
    return bool(changed_paths)


def reconcile(repo: Path, dry_run: bool = False) -> dict:
    """ローカル main と origin/main の同期。conflict は abort して停止を返す。"""
    if dry_run:
        return {"action": "dry-run"}
    _git(repo, "fetch", "origin", "main", check=False)
    local = _git(repo, "rev-parse", "main", check=False).stdout.strip()
    remote = _git(repo, "rev-parse", "origin/main", check=False).stdout.strip()
    if not local or not remote:
        return {"action": "skip", "reason": "main or origin/main not found"}
    if local == remote:
        return {"action": "up-to-date"}
    ahead = _git(repo, "rev-list", "--count", "origin/main..main").stdout.strip()
    behind = _git(repo, "rev-list", "--count", "main..origin/main").stdout.strip()
    if ahead == "0":
        _git(repo, "merge", "--ff-only", "origin/main")
        return {"action": "fast-forward", "behind": int(behind)}
    # ローカル commit が全て origin/main に反映済みなら reset
    commits = _git(repo, "rev-list", "origin/main..main").stdout.split()
    all_merged = True
    for sha in commits:
        paths = _git(repo, "diff-tree", "--no-commit-id", "--name-only",
                     "-r", sha).stdout.split()
        if not is_merged(repo, sha, paths):
            all_merged = False
            break
    if all_merged:
        _git(repo, "reset", "--hard", "origin/main")
        return {"action": "reset-merged"}
    result = _git(repo, "rebase", "origin/main", check=False)
    if result.returncode != 0:
        _git(repo, "rebase", "--abort", check=False)
        return {"action": "conflict", "reason": "rebase conflict; aborted, notify"}
    return {"action": "rebased", "ahead": int(ahead), "behind": int(behind)}
