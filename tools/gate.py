#!/usr/bin/env python3
"""App 側マージゲート（docs/gate.md）。

PR の変更パス・レビュー・必須チェックから merge 可否を決定論的に判定する。
- 保護パス（`brain_common.PROTECTED_PREFIXES` / `PROTECTED_FILES`）を含む
  PR は、`config/brain.yaml` の `human_login` による APPROVED レビューが必須。
- 必須チェック（既定 `validate`）が success であること。
- GitHub の Ruleset が使えない環境向けに、main への直接 push を事後監査する
  `audit-direct` サブコマンドを提供する（秘密の値は読まない・出さない）。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import is_protected, load_yaml  # noqa: E402
from brain_git import git_run  # noqa: E402

REQUIRED_CHECKS = ("validate",)


def load_human_login(repo: Path) -> str | None:
    """instance の config/brain.yaml から承認可能な人間 login を読む。"""
    path = Path(repo) / "config" / "brain.yaml"
    try:
        data = load_yaml(path) or {}
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    login = data.get("human_login")
    return str(login) if login else None


def _check_success(checks, required) -> tuple[bool, list[str]]:
    """必須チェックがすべて success かを判定する。"""
    rows = [c for c in (checks or []) if isinstance(c, dict)]
    reasons: list[str] = []
    for name in required:
        matched = [c for c in rows if c.get("name") == name]
        if not matched:
            reasons.append(f"必須チェック {name} が無い")
            continue
        if not any(str(c.get("conclusion", "")).lower() == "success"
                   for c in matched):
            reasons.append(f"必須チェック {name} が success でない")
    return (not reasons), reasons


def _approved_by_human(reviews, human_login: str | None,
                       head_sha: str) -> tuple[bool, list[str]]:
    if not human_login:
        return False, ["human_login 未設定（config/brain.yaml）"]
    for r in reviews or []:
        if not isinstance(r, dict):
            continue
        if str(r.get("state", "")).upper() != "APPROVED":
            continue
        user = r.get("user")
        login = user.get("login") if isinstance(user, dict) else None
        if login != human_login:
            continue
        commit_id = r.get("commit_id")
        if commit_id and head_sha and commit_id != head_sha:
            continue
        return True, []
    return False, [f"{human_login} の APPROVED レビューが無い"]


def evaluate_merge(paths, reviews, head_sha: str, checks=None,
                   human_login: str | None = None,
                   required_checks=REQUIRED_CHECKS) -> dict:
    """変更パス・レビュー・チェックから merge 可否を返す。"""
    paths = [str(p) for p in (paths or [])]
    protected = sorted({p for p in paths if is_protected(p)})
    checks_ok, reasons = _check_success(checks, required_checks)
    approved = True
    if protected:
        approved, why = _approved_by_human(reviews, human_login, head_sha)
        reasons.extend(why)
    return {
        "mergeable": not reasons,
        "head_sha": head_sha or None,
        "protected_paths": protected,
        "human_login_configured": bool(human_login),
        "checks_ok": checks_ok,
        "approved": approved,
        "reasons": reasons,
    }


def audit_direct(repo: Path, count: int = 20) -> dict:
    """main 履歴の直接 push 疑いを検出する（決定論・読み取り専用）。

    判定:
    - マージコミット（`Merge pull request` 等の2親コミット）は対象外。
    - squash merge（件名末尾が `(#<PR番号>)`。単一親のため旧判定では
      全件が直接 push 疑いになる誤検知 #134）は対象外。
    - 初期コミット（親なし）は対象外。
    - GitHub Actions bot による自動コミット（curator 等）は対象外。
    - それ以外の直近コミットを直接 push 疑いとして返す。
    ローカル git のみで判定する近似であり、件名末尾の PR 番号は
    直接 push でも偽装できるため、最終確認は PR 紐付けで行う。
    `human_login`（config/brain.yaml）が無い repo（public 単体等）では
    監査対象外として ok=True + skipped を返す。
    """
    if not load_human_login(repo):
        return {"ok": True, "skipped": "human_login not configured",
                "checked": 0, "direct_candidates": []}
    proc = git_run(repo, "log", f"-n{int(count)}",
                   "--format=%H%x09%P%x09%an%x09%ae%x09%s")
    rc, out, err = proc.returncode, proc.stdout, proc.stderr
    if rc != 0:
        return {"ok": False, "error": (err or out).strip(),
                "checked": 0, "direct_candidates": []}
    candidates = []
    checked = 0
    for line in out.splitlines():
        parts = line.split("\t", 4)
        if len(parts) < 5:
            continue
        sha, parents, author, email, subject = parts
        checked += 1
        if not parents.strip():
            continue  # 初期コミット
        if len(parents.split()) > 1:
            continue  # マージコミット
        if subject.startswith("Merge pull request"):
            continue
        if re.search(r"\(#\d+\)\s*$", subject):
            continue  # squash merge（#134 誤検知対策）
        if email.endswith("@users.noreply.github.com") and \
                "github-actions" in email:
            continue  # 中央実行 bot
        candidates.append({"sha": sha[:12], "author": author,
                           "subject": subject})
    return {"ok": not candidates, "checked": checked,
            "count_requested": int(count),
            "direct_candidates": candidates}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="App 側マージゲート / 直接push監査")
    sub = ap.add_subparsers(dest="cmd", required=True)
    audit = sub.add_parser("audit-direct", help="main 直接 push 疑いを監査")
    audit.add_argument("--repo", default=".")
    audit.add_argument("--count", type=int, default=20)
    args = ap.parse_args(argv)
    if args.cmd == "audit-direct":
        result = audit_direct(Path(args.repo), args.count)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
