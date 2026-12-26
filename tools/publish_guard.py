"""publish fail-closed ガード（変更制御層 Phase 0）。

下層（sync_daemon / repo_sync / night-sync / curator / scoped publish）が
共通で通る認証・検証の関所。方針:

- agent.env を自動読込み（環境変数が優先）
- 認証不足なら commit 前に非ゼロ終了（暗黙 dry-run へ落ちない）
- dry-run は明示フラグのときだけ
- push / PR / merge は remote 実在を確認できない限り成功扱いしない

github_app.GitHubApp 自体は従来どおり「鍵が無ければ dry_run=True」で
互換を保つ。publish 経路は必ず本モジュール経由で fail-closed にする。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from envfile import expand_path, parse_env_file  # noqa: E402

# 自動読込みするキー（秘密値は読み込むがログ・出力へ出さない）
AUTO_ENV_KEYS = (
    "MUSE_BRAIN_AGENT", "MUSE_BRAIN_REPO", "MUSE_BRAIN_DEPLOY_REPO",
    "MUSE_BRAIN_AUTHORING_REPO", "MUSE_BRAIN_REPO_SLUG", "MUSE_BRAIN_APP_ID",
    "MUSE_BRAIN_INSTALLATION_ID", "MUSE_BRAIN_KEY_FILE", "MUSE_BRAIN_TOKEN",
    "MUSE_BRAIN_ADMIN_TOKEN", "MUSE_BRAIN_ADMIN_TOKEN_FILE",
    "MUSE_BRAIN_TOKEN_FILE", "MUSE_BRAIN_API_BASE",
)

# 正本反映の段階（この順に進む。「反映完了」は DESIRED_GENERATED のみ）
STAGES = ("LOCAL_COMMIT_READY", "PUSHED", "PR_CREATED", "MERGED",
          "DESIRED_GENERATED")

STAGE_RANK = {name: i for i, name in enumerate(STAGES)}


class PublishError(RuntimeError):
    """fail-closed で publish を止めたときの例外。"""

    def __init__(self, message: str, code: str = "PUBLISH_BLOCKED",
                 stage: str | None = None, branch: str | None = None,
                 pr: dict | None = None):
        super().__init__(message)
        self.code = code
        # 失敗した段階（段階別 rollback の判定に使う）。None は下層が埋める。
        self.stage = stage
        self.branch = branch
        self.pr = pr


def default_env_file() -> Path:
    override = os.environ.get("MUSE_BRAIN_ENV_FILE")
    if override:
        return expand_path(override)
    return Path.home() / ".config" / "muse-brain" / "agent.env"


def load_agent_env_into_environ(env_file: Path | None = None) -> dict:
    """agent.env を os.environ へ「未設定キーのみ」補完する。

    既存の環境変数が優先（明示上書きを許す）。読込み成否とキー名だけ返し、
    値は返さない。
    """
    path = env_file or default_env_file()
    loaded: list[str] = []
    if not path.is_file():
        return {"env_file": str(path), "loaded": loaded, "found": False}
    try:
        values = parse_env_file(path)
    except OSError:
        return {"env_file": str(path), "loaded": loaded, "found": True}
    for key in AUTO_ENV_KEYS:
        value = values.get(key)
        if value and not os.environ.get(key):
            os.environ[key] = value
            loaded.append(key)
    return {"env_file": str(path), "loaded": loaded, "found": True}


def auth_missing_reasons(agent: str, repo: Path | None = None) -> list[str]:
    """GitHub App publish に不足している設定（キー名のみ、値は出さない）。"""
    from github_app import key_path, resolve_repo_slug
    missing = []
    if not os.environ.get("MUSE_BRAIN_APP_ID"):
        missing.append("MUSE_BRAIN_APP_ID")
    if not os.environ.get("MUSE_BRAIN_INSTALLATION_ID"):
        missing.append("MUSE_BRAIN_INSTALLATION_ID")
    if not resolve_repo_slug():
        missing.append("MUSE_BRAIN_REPO_SLUG(or repo_slug)")
    if not key_path(agent).is_file():
        missing.append(f"key:{key_path(agent)}")
    return missing


def require_publish_auth(agent: str, repo: Path | None = None,
                         env_file: Path | None = None) -> dict:
    """publish 前 preflight。不足があれば commit 前に PublishError。

    認証情報は値ではなく「充足したキー名」だけ返す。
    """
    env = load_agent_env_into_environ(env_file)
    missing = auth_missing_reasons(agent, repo)
    if missing:
        raise PublishError(
            "publish blocked (fail-closed): GitHub App auth incomplete: "
            + ", ".join(missing)
            + " (set agent.env or pass --dry-run explicitly)",
            code="AUTH_MISSING")
    return {"agent": agent, "auth": "ok", "env_loaded": env["loaded"]}


def require_real_app(app) -> None:
    """GitHubApp が dry-run でないことを確認（明示 dry-run 以外で止める）。"""
    if getattr(app, "dry_run", True):
        raise PublishError(
            "publish blocked (fail-closed): GitHubApp is dry-run; "
            "pass --dry-run explicitly for a plan-only run",
            code="APP_DRYRUN")


def _api_or_fail(app, method: str, path: str, code: str, body=None):
    try:
        result = app.api(method, path, body) if body is not None \
            else app.api(method, path)
    except Exception as exc:  # ネットワーク・HTTP 失敗は成功扱いしない
        raise PublishError(f"{method} {path} failed: {exc}", code=code) from exc
    if result is None:
        raise PublishError(f"{method} {path} returned nothing (fail-closed)",
                           code=code)
    return result


def verify_remote_branch(app, branch: str, head_sha: str) -> dict:
    """push 後に remote branch が head_sha を指しているか確認する。"""
    slug = app.repo_slug
    ref = _api_or_fail(
        app, "GET", f"/repos/{slug}/git/ref/heads/{branch}",
        "REMOTE_BRANCH_MISSING")
    if isinstance(ref, list):
        # GitHub の ref 一覧応答（複数一致）も受ける
        ref = next((r for r in ref if isinstance(r, dict)), {})
    if not isinstance(ref, dict):
        ref = {}
    sha = ((ref.get("object") or {}).get("sha") or "")
    if sha != head_sha:
        raise PublishError(
            f"remote branch {branch} sha mismatch: remote={sha[:12] or 'none'} "
            f"expected={head_sha[:12]}", code="REMOTE_SHA_MISMATCH")
    return {"branch": branch, "sha": sha}


def verify_pr(app, pr: dict | None) -> dict:
    """create_pr の戻りに番号と URL があることを確認する。"""
    if not isinstance(pr, dict) or not pr.get("number"):
        raise PublishError("PR creation returned no number (fail-closed)",
                           code="PR_MISSING")
    if not pr.get("html_url"):
        raise PublishError("PR creation returned no url (fail-closed)",
                           code="PR_URL_MISSING")
    return {"number": pr["number"], "url": pr["html_url"]}


def verify_merged(app, pr_number: int) -> dict:
    """merge 後に PR が merged であることと merge commit sha を確認する。"""
    slug = app.repo_slug
    pr = _api_or_fail(app, "GET", f"/repos/{slug}/pulls/{pr_number}",
                      "MERGE_VERIFY_FAILED")
    if not pr.get("merged"):
        raise PublishError(
            f"PR #{pr_number} is not merged after merge call (fail-closed)",
            code="MERGE_NOT_CONFIRMED")
    sha = pr.get("merge_commit_sha") or ""
    if not sha:
        raise PublishError(
            f"PR #{pr_number} merged without merge_commit_sha", code="MERGE_SHA_MISSING")
    return {"merged": True, "merge_commit_sha": sha,
            "url": pr.get("html_url")}


def delete_remote_branch(app, branch: str) -> dict:
    """publish 失敗時に孤児化した remote branch を掃除する（best-effort）。"""
    try:
        app.api("DELETE", f"/repos/{app.repo_slug}/git/refs/heads/{branch}")
        return {"branch": branch, "deleted": True}
    except Exception as exc:
        return {"branch": branch, "deleted": False,
                "error": type(exc).__name__}


def dispatch_publish_desired(app, ref: str = "main") -> dict:
    """main 反映後に publish-desired workflow を即時起動する（best-effort）。

    失敗しても publish 自体は成功扱いだが、結果を明示して返す。
    """
    slug = app.repo_slug
    try:
        result = app.api(
            "POST", f"/repos/{slug}/actions/workflows/publish-desired.yml/dispatches",
            {"ref": ref})
        return {"dispatched": True, "result": bool(result) or True}
    except Exception as exc:
        return {"dispatched": False, "error": type(exc).__name__,
                "detail": str(exc)[:200]}


def stage_of(flags: dict) -> str:
    """成果フラグから最も進んだ段階名を返す。"""
    reached = "LOCAL_COMMIT_READY"
    order = [
        ("pushed", "PUSHED"),
        ("pr_created", "PR_CREATED"),
        ("merged", "MERGED"),
        ("desired_generated", "DESIRED_GENERATED"),
    ]
    for key, name in order:
        if flags.get(key):
            reached = name
    return reached


def is_complete(stage: str) -> bool:
    return STAGE_RANK.get(stage, -1) >= STAGE_RANK["DESIRED_GENERATED"]
