#!/usr/bin/env python3
"""変更検知で自動 pull（2026-12-25 本人指示）。

heal hook（poll=300秒）から呼ばれ、origin/main の変更を検知して
安全な場合だけ fast-forward pull する。新規 hook は増やさない。
fetch は App token の発行コストと GitHub への負荷を抑えるため
既定 3600 秒にスロットルする（目安「1時間ごとの origin/main 確認」。
失敗時は 900 秒で再試行）。判定（dirty / 分岐 / behind）は毎 poll
ローカル ref だけで行うため、dirty が解消すれば次の poll（最大
300 秒）で pull できる。

安全条件（すべて満たす時だけ pull）:
  - 現在ブランチが main
  - tracked な未コミット変更が無い（untracked は incoming 差分と
    パスが衝突する場合のみ止める。git 自体も上書きしない）
  - ローカル ahead が 0（ff-only 可能）。分岐時は pull しない
上書き・未コミット破棄・rebase・reset は一切しない。

pull 後は render し、コアファイル差分を検知して needs_agent で
返す（書込は既存経路どおり agent の write ツール。script-sync は
呼出側 heal.sh が pull 後に実行する）。dirty / 分岐で止めた場合は
needs_agent=true だが、同一 signature の再通知は既定 6 時間抑止
する（drift_check と同値）。fetch 失敗・App なしは unknown として
無音（乖離と誤判定しない）。

token は URL・argv に載せず brain_git.git_auth_env（環境変数
http.extraHeader）で渡す。stderr は mask_secrets で伏せる。
fetch は refs/remotes/origin/main を更新するため、認証なし fetch
が失敗する private repo でも drift_check が新鮮な ref で照合できる。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import default_state_dir, repo_lock  # noqa: E402
from brain_git import (  # noqa: E402
    git_auth_env, git_run, github_https_url, mask_secrets,
)
from github_app import GitHubApp  # noqa: E402

STATE_NAME = "auto-pull-state.json"
DEFAULT_FETCH_INTERVAL_SEC = 3600
FETCH_RETRY_SEC = 900
DEFAULT_RENOTIFY_SEC = 6 * 3600
DIRTY_PATHS_CAP = 20
# night_sync.CORE_KEYS と同値（循環 import を避けここに置く。
# night_sync 側を変更したらこちらも追随すること）。
CORE_KEYS = ["agents_md", "memory_index", "user_md", "tools_md",
             "soul_md", "identity_md", "alignment_summary"]


def _git(repo: Path, *args: str, env: dict | None = None):
    base = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if env is not None:
        base.update(env)
    return git_run(repo, *args, env=base)


def _read_state(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / STATE_NAME).read_text(
            encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(state_dir: Path, state: dict) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        tmp = (state_dir / STATE_NAME).with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, state_dir / STATE_NAME)
    except OSError:
        pass  # 状態保存失敗でも判定結果は返す（抑止は best-effort）


def worktree_dirty(repo: Path) -> dict | None:
    """tracked 変更と untracked を分けて返す。判定不能は None。"""
    r = _git(repo, "status", "--porcelain", "--untracked-files=all")
    if r.returncode != 0:
        return None
    tracked, untracked = [], []
    for line in r.stdout.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        (untracked if line[:2] == "??" else tracked).append(path)
    return {"tracked": tracked, "untracked": untracked}


def fetch_origin_main(repo: Path, agent: str,
                      remote_url: str | None = None,
                      token: str | None = None) -> dict:
    """App token で origin/main を fetch。失敗は unknown（無音）。"""
    url = remote_url
    tok = token
    if url is None:
        app = GitHubApp(agent)
        if app.dry_run or not app.repo_slug:
            return {"status": "unknown", "reason": "skip-no-app",
                    "detail": "鍵/App設定なし"}
        url = github_https_url(app.repo_slug)
        try:
            tok = app.token()
        except Exception as exc:  # token 発行失敗も unknown
            return {"status": "unknown", "reason": "token-failed",
                    "detail": type(exc).__name__}
    env = git_auth_env(tok) if tok else None
    r = _git(repo, "fetch", "-q", url,
             "+refs/heads/main:refs/remotes/origin/main", env=env)
    if r.returncode != 0:
        detail = mask_secrets((r.stderr or "").strip(),
                              (tok,) if tok else ())[-300:]
        return {"status": "unknown", "reason": "fetch-failed",
                "detail": detail}
    return {"status": "ok"}


def _notify(state: dict, signature: str, now: float,
            renotify_sec: int) -> bool:
    """同一 signature の再通知抑止。wake すべきなら True。"""
    if not signature:
        state["signature"] = ""
        return False
    same = signature == state.get("signature")
    last = float(state.get("last_wake_epoch") or 0)
    state["signature"] = signature
    if same and last and (renotify_sec <= 0
                          or now - last < renotify_sec):
        return False
    state["last_wake_epoch"] = now
    return True


def run_auto_pull(repo: Path, home: Path, agent: str,
                  state_dir: Path | None = None,
                  now: float | None = None,
                  fetch_interval: int = DEFAULT_FETCH_INTERVAL_SEC,
                  renotify_sec: int = DEFAULT_RENOTIFY_SEC,
                  dry_run: bool = False,
                  remote_url: str | None = None,
                  token: str | None = None,
                  render_fn=None, core_diff_fn=None) -> dict:
    """1 poll 分。結果 dict の needs_agent が wake 要否。"""
    now = time.time() if now is None else now
    state_dir = state_dir or (Path.home() / "hooks" / "state"
                              / "auto-pull")
    state = _read_state(state_dir)
    result: dict = {"needs_agent": False, "dry_run": dry_run}

    # --- fetch（スロットル。dry_run でも ref 更新のみ許可） ---
    last_fetch = float(state.get("last_fetch_epoch") or 0)
    interval = fetch_interval if state.get("fetch_ok", True) \
        else min(fetch_interval, FETCH_RETRY_SEC)
    fetched = False
    if now - last_fetch >= interval:
        fetch = fetch_origin_main(repo, agent, remote_url, token)
        fetched = True
        state["last_fetch_epoch"] = now
        state["fetch_ok"] = fetch["status"] == "ok"
        result["fetch"] = fetch
        if fetch["status"] != "ok":
            # unknown: 乖離と誤判定しない。古い ref でも pull しない
            # （behind 判定の根拠が無いため）。次回再試行まで無音。
            result.update(action="unknown", reason=fetch["reason"])
            if not dry_run:
                _write_state(state_dir, state)
            return result
    result["fetched"] = fetched

    # --- 判定（毎 poll、ローカル ref のみ） ---
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    head = _git(repo, "rev-parse", "HEAD")
    remote = _git(repo, "rev-parse", "--verify", "-q", "origin/main")
    if head.returncode != 0 or remote.returncode != 0:
        result.update(action="unknown", reason="ref-missing")
        if not dry_run:
            _write_state(state_dir, state)
        return result
    head_sha, remote_sha = head.stdout.strip(), remote.stdout.strip()
    result.update(branch=branch or "(detached)", head=head_sha[:7],
                  origin_main=remote_sha[:7])
    counts = _git(repo, "rev-list", "--left-right", "--count",
                  "HEAD...origin/main")
    if counts.returncode != 0:
        result.update(action="unknown", reason="rev-list-failed")
        if not dry_run:
            _write_state(state_dir, state)
        return result
    ahead, behind = (int(x) for x in counts.stdout.split())
    result.update(ahead=ahead, behind=behind)

    def finish(action: str, signature: str = "", **extra) -> dict:
        result.update(action=action, **extra)
        result["needs_agent"] = _notify(state, signature, now,
                                        renotify_sec) \
            if signature else bool(extra.get("needs_agent"))
        result["suppressed"] = bool(signature) \
            and not result["needs_agent"]
        if not dry_run:
            _write_state(state_dir, state)
        return result

    if behind == 0:
        # up-to-date / ahead のみ。ahead の wake は drift_check 担当
        # （二重起床を避ける）。signature は消して次回分岐で即通知。
        state["signature"] = ""
        return finish("up-to-date" if ahead == 0 else "ahead")
    if branch != "main":
        return finish("skip-not-main",
                      signature=f"not-main:{branch}:{remote_sha}",
                      detail="main 以外のブランチでは pull しない")
    if ahead > 0:
        return finish("skip-diverged",
                      signature=f"diverged:{head_sha}:{remote_sha}",
                      detail="ローカル分岐あり、pull しない（手動確認）")
    dirty = worktree_dirty(repo)
    if dirty is None:
        return finish("unknown", reason="git-status-failed")
    if dirty["tracked"]:
        return finish("skip-dirty",
                      signature=f"dirty:{remote_sha}",
                      dirty_paths=dirty["tracked"][:DIRTY_PATHS_CAP],
                      detail="未コミット変更あり、pull しない")
    if dirty["untracked"]:
        incoming = _git(repo, "diff", "--name-only", "-z",
                        "HEAD", "origin/main")
        incoming_paths = {p for p in incoming.stdout.split("\0") if p}
        clash = sorted(set(dirty["untracked"]) & incoming_paths)
        if clash:
            return finish("skip-dirty",
                          signature=f"dirty-untracked:{remote_sha}",
                          dirty_paths=clash[:DIRTY_PATHS_CAP],
                          detail="untracked が incoming と衝突、"
                                 "pull しない")
    if dry_run:
        return finish("would-pull")
    # --- ff-only pull（git が dirty 上書きを拒否する二重防御） ---
    with repo_lock(default_state_dir() / "muse-repo.lock") as locked:
        if locked is None:
            return finish("skip-locked",
                          detail="他プロセスが repo を使用中")
        # lock 取得後に再確認（判定と pull の間の競合を閉じる）
        dirty2 = worktree_dirty(repo)
        head2 = _git(repo, "rev-parse", "HEAD").stdout.strip()
        if head2 != head_sha or (dirty2 and dirty2["tracked"]):
            return finish("skip-dirty",
                          signature=f"dirty:{remote_sha}",
                          detail="pull 直前に状態変化、次 poll で再判定")
        r = _git(repo, "merge", "-q", "--ff-only", "origin/main")
        if r.returncode != 0:
            detail = mask_secrets((r.stderr or "").strip())[-300:]
            return finish("skip-not-ff",
                          signature=f"not-ff:{head_sha}:{remote_sha}",
                          detail=detail or "ff-only 不可")
    state["signature"] = ""
    result.update(action="pulled", head=remote_sha[:7],
                  pulled_commits=behind)
    # --- render → コア差分検知（既存 wake 経路へ） ---
    try:
        if render_fn is None:
            import link as link_mod
            render_fn = link_mod.render
            core_diff_fn = core_diff_fn or (
                lambda: link_mod.content_sync(
                    repo, home, agent, dry_run=True, enable=CORE_KEYS))
        manifest = render_fn(repo, agent)
        result["render_total_bytes"] = (manifest or {}).get(
            "total_bytes")
        rows = core_diff_fn() if core_diff_fn else []
        from night_sync import wake_diffs
        diffs, _no_wake = wake_diffs(rows)
        result["core_diffs"] = diffs
        result["needs_agent"] = bool(diffs)
    except Exception as exc:
        result["render_error"] = type(exc).__name__
        result["needs_agent"] = True
    if not dry_run:
        _write_state(state_dir, state)
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="変更検知で自動 pull")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--agent",
                    default=os.environ.get("MUSE_BRAIN_AGENT", ""))
    ap.add_argument("--state", default=str(
        Path.home() / "hooks" / "state" / "auto-pull"))
    ap.add_argument("--fetch-interval", type=int,
                    default=int(os.environ.get(
                        "MUSE_BRAIN_AUTO_PULL_FETCH_INTERVAL_SEC",
                        DEFAULT_FETCH_INTERVAL_SEC)))
    ap.add_argument("--renotify-sec", type=int,
                    default=DEFAULT_RENOTIFY_SEC)
    ap.add_argument("--dry-run", action="store_true",
                    help="fetch と判定のみ（merge/render/state書込なし）")
    ap.add_argument("--now", type=float, default=None,
                    help="現在時刻 epoch（テスト用注入）")
    args = ap.parse_args(argv)
    if not args.agent:
        ap.error("--agent is required (or set MUSE_BRAIN_AGENT)")
    out = run_auto_pull(Path(args.repo), Path(args.home), args.agent,
                        state_dir=Path(args.state), now=args.now,
                        fetch_interval=args.fetch_interval,
                        renotify_sec=args.renotify_sec,
                        dry_run=args.dry_run)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
