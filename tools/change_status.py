#!/usr/bin/env python3
"""変更（merged commit 単位）の rollout 状態導出（SCT-lite）。

新しい ACK 基盤は作らない。既存 status_reports（desired_commit / conformance /
core_hashes）を読み、git の祖先関係と hash 一致から agent ごとの状態を導く:

  pending        status 未報告
  stale          agent の desired_commit が対象 commit を含まない
  fetched        対象 commit は holder だが、影響 core ファイルの hash が不一致
  materialized   desired_commit が対象 commit を含み、影響 hash が一致（通常完了）

祖先関係で見るので、途中 revision を飛ばして最新へ追従した agent も
「適用済み」と判定できる。1台オフラインでも authoring 完了は別扱い。

期待 hash は API ではなく照会側の手元 repo で対象 commit を render して
計算する（deploy clone と同じ desired_state.build_desired_state。一時
worktree に対象 commit を展開し、render 後に削除する）。desired 取得 API は
使わない（Workers 側の desired 取得エンドポイントは廃止済み）。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import change_policy  # noqa: E402
import desired_state  # noqa: E402
from brain_git import child_git_env  # noqa: E402
from client_core import _http_json  # noqa: E402

TIMEOUT = 15.0
DEFAULT_ADMIN_TOKEN_FILE = "~/.config/brainstitch/admin.token"


def load_api_token(token_file: str | Path | None = None) -> str:
    """API token を解決する（argv 渡しなし）。token-file > env。

    明示指定が無ければ MUSE_BRAIN_ADMIN_TOKEN_FILE → 既定 admin.token →
    MUSE_BRAIN_ADMIN_TOKEN / MUSE_BRAIN_TOKEN の順。読めないファイルは
    次の候補へ落とす（存在しないだけの既定パスで停止しない）。
    """
    candidates: list[Path] = []
    if token_file:
        candidates.append(Path(token_file).expanduser())
    else:
        env_file = os.environ.get("MUSE_BRAIN_ADMIN_TOKEN_FILE")
        if env_file:
            candidates.append(Path(env_file).expanduser())
        candidates.append(Path(DEFAULT_ADMIN_TOKEN_FILE).expanduser())
    for path in candidates:
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    for key in ("MUSE_BRAIN_ADMIN_TOKEN", "MUSE_BRAIN_TOKEN"):
        value = os.environ.get(key, "")
        if value:
            return value
    return ""


def _git_out(repo: Path, *args) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True,
                       env=child_git_env())
    return r.stdout.strip() if r.returncode == 0 else ""


def _git_ok(repo: Path, *args) -> bool:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True,
                          env=child_git_env()).returncode == 0


def fetch_origin(repo: Path, timeout: float = 20.0) -> bool:
    """origin/main を取得（失敗しても例外にしない。プロンプトは抑止）。"""
    import os
    env = {**child_git_env(), "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin",
                            "main"], capture_output=True, text=True,
                           timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def changed_paths(repo: Path, sha: str) -> list[str]:
    """squash merge commit の親との差分パス。root commit は全ファイル。

    git 失敗（object 不在等）は情報欠落として例外にする（空扱いにしない）。
    """
    parent_r = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", f"{sha}^1"],
        capture_output=True, text=True, env=child_git_env())
    if parent_r.returncode == 0 and parent_r.stdout.strip():
        diff = subprocess.run(
            ["git", "-C", str(repo), "diff", "--name-only",
             parent_r.stdout.strip(), sha], capture_output=True, text=True,
            env=child_git_env())
        if diff.returncode != 0:
            raise RuntimeError(
                f"git diff failed for {sha[:12]}: {diff.stderr.strip()[:200]}")
        out = diff.stdout
    else:
        # 親が無い = root commit。ただし sha 自体が不明なら失敗として扱う
        ls = subprocess.run(
            ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", sha],
            capture_output=True, text=True, env=child_git_env())
        if ls.returncode != 0:
            raise RuntimeError(
                f"commit not found in local git: {sha[:12]}: "
                f"{ls.stderr.strip()[:200]}")
        out = ls.stdout
    return sorted(p for p in out.splitlines() if p.strip())


def is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    if not ancestor or not descendant:
        return False
    if not _git_ok(repo, "cat-file", "-e", f"{descendant}^{{commit}}"):
        # shallow clone 等で不明: 文字列一致のみ許容
        return ancestor == descendant
    return _git_ok(repo, "merge-base", "--is-ancestor", ancestor, descendant)


def discover_agents(repo: Path) -> list[str]:
    base = repo / "agents"
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir()
                  if p.is_dir() and not p.name.startswith("."))


def _api_get(api_base: str, token: str, path: str) -> dict:
    return _http_json("GET", f"{api_base.rstrip('/')}{path}", token, TIMEOUT)


def _latest_status(api_base: str, token: str, agent: str) -> dict | None:
    data = _api_get(api_base, token,
                    f"/v1/status?agent={agent}&limit=1")
    statuses = data.get("statuses") or []
    return statuses[0] if statuses else None


@contextmanager
def render_worktree(repo: Path, sha: str):
    """対象 commit を一時 worktree へ展開する。作れない場合は None を渡す。

    render 計算（desired_state.build_desired_state）専用。終了時に必ず削除する。
    """
    tmp = tempfile.mkdtemp(prefix="brainstitch-status-")
    worktree = Path(tmp) / "tree"
    env = {**child_git_env(), "GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", "--detach",
             "--quiet", str(worktree), sha],
            capture_output=True, text=True, env=env)
    except OSError:
        r = None
    if r is None or r.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        yield None
        return
    try:
        yield worktree
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force",
             str(worktree)], capture_output=True, env=env)
        subprocess.run(["git", "-C", str(repo), "worktree", "prune"],
                       capture_output=True, env=env)
        shutil.rmtree(tmp, ignore_errors=True)


def expected_core_hashes(worktree: Path | None,
                         agent: str) -> dict[str, str] | None:
    """対象 commit を render して agent の期待 core hash（key→sha256）を返す。

    render できない（agent 不在・設定不正等）場合は None（未検証扱い）。
    """
    if worktree is None:
        return None
    try:
        desired = desired_state.build_desired_state(worktree, agent)
    except Exception:
        return None
    return {c["key"]: c["sha256"]
            for c in (desired.get("core_files") or [])
            if isinstance(c, dict) and c.get("key")}


def derive_agent_state(repo: Path, sha: str, affected_keys: list[str],
                       status: dict | None,
                       expected_hashes: dict[str, str] | None) -> dict:
    """1 agent 分の状態を純関数的に導出する。

    expected_hashes は対象 commit を手元 repo で render した期待 hash
    （key→sha256）。None は未計算（未検証）で materialized にしない。
    """
    if not status:
        return {"state": "pending", "reasons": ["no status reported"]}
    agent_commit = status.get("desired_commit") or ""
    if not is_ancestor(repo, sha, agent_commit):
        return {"state": "stale", "desired_commit": agent_commit,
                "reasons": ["agent desired_commit does not contain change"]}
    if affected_keys:
        if expected_hashes is None:
            return {"state": "fetched", "desired_commit": agent_commit,
                    "reasons": ["expected hashes unavailable "
                                "(render at target commit failed)"]}
        actual = status.get("core_hashes") or {}
        missing = [k for k in affected_keys if k not in expected_hashes]
        if missing:
            # 期待 hash が無い = 未検証。materialized にしない。
            return {"state": "fetched", "desired_commit": agent_commit,
                    "reasons": [f"desired missing key: {k}" for k in missing]}
        bad = [k for k in affected_keys
               if actual.get(k) != expected_hashes[k]]
        if bad:
            return {"state": "fetched", "desired_commit": agent_commit,
                    "reasons": [f"hash mismatch: {k}" for k in bad]}
        return {"state": "materialized", "desired_commit": agent_commit,
                "reasons": [], "verified_keys": sorted(affected_keys)}
    # 影響 core ファイルが無い変更（rules/tools 等）は conformance ok を条件にする
    if status.get("conformance") == "ok":
        return {"state": "materialized", "desired_commit": agent_commit,
                "reasons": [], "verified_keys": []}
    return {"state": "fetched", "desired_commit": agent_commit,
            "reasons": ["conformance is not ok"]}


def rollout_status(repo: Path, sha: str, agents: list[str],
                   api_base: str, token: str) -> dict:
    repo = Path(repo)
    try:
        paths = changed_paths(repo, sha)
    except RuntimeError as exc:
        # 差分取得失敗を「影響なし」に潰さない（状態導出を中止）
        return {"commit": sha, "error": str(exc),
                "agents": [], "rollout": "unknown", "pending_agents": []}
    affected = change_policy.likely_affected_core_keys(paths, agents)
    rows = []
    with render_worktree(repo, sha) as worktree:
        for agent in agents:
            try:
                status = _latest_status(api_base, token, agent)
            except Exception as exc:
                rows.append({"agent": agent, "state": "unknown",
                             "reasons": [f"status query failed: {exc}"]})
                continue
            expected = None
            if affected and status and is_ancestor(
                    repo, sha, status.get("desired_commit") or ""):
                expected = expected_core_hashes(worktree, agent)
            state = derive_agent_state(repo, sha, affected, status, expected)
            if status:
                state["reported_at"] = status.get("reported_at")
                state["conformance"] = status.get("conformance")
                state["core_hashes"] = status.get("core_hashes")
            rows.append({"agent": agent, **state})
    all_done = bool(rows) and all(r["state"] == "materialized" for r in rows)
    return {
        "commit": sha,
        "changed_paths": paths,
        "affected_core_keys": affected,
        "agents": rows,
        "rollout": "complete" if all_done else "partial",
        "pending_agents": [r["agent"] for r in rows
                           if r["state"] != "materialized"],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="変更 rollout 状態（SCT-lite）",
                                 allow_abbrev=False)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--sha", default=None, help="対象 merged commit（既定 origin/main）")
    ap.add_argument("--agent", action="append", default=[], help="対象 agent（複数可）")
    ap.add_argument("--api-base", default=None,
                    help="既定 MUSE_BRAIN_API_BASE")
    ap.add_argument("--token-file", default=None,
                    help="token ファイル。既定 MUSE_BRAIN_ADMIN_TOKEN or MUSE_BRAIN_TOKEN")
    ap.add_argument("--pending", action="store_true",
                    help="未 materialized の agent だけ表示")
    ap.add_argument("--json", action="store_true", help="JSON で出力")
    args = ap.parse_args(argv)
    import os
    repo = Path(args.repo).expanduser().resolve()
    sha = args.sha or _git_out(repo, "rev-parse", "origin/main") \
        or _git_out(repo, "rev-parse", "HEAD")
    if not sha:
        print(json.dumps({"error": "target commit not found"}), file=sys.stderr)
        return 1
    agents = args.agent or discover_agents(repo)
    api_base = args.api_base or os.environ.get("MUSE_BRAIN_API_BASE", "")
    token = load_api_token(args.token_file)
    if not api_base or not token:
        print(json.dumps({"error": "API not configured "
                          "(MUSE_BRAIN_API_BASE + admin/agent token)"}),
              file=sys.stderr)
        return 1
    result = rollout_status(repo, sha, agents, api_base, token)
    if args.pending:
        result["agents"] = [r for r in result["agents"]
                            if r["state"] != "materialized"]
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["rollout"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
