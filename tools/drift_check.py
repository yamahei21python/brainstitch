#!/usr/bin/env python3
"""muse-brain 乖離検知（drift check、2026-12-25）。

heal hook（poll=300秒）から呼ばれ、clone と home 配置が正本から
乖離していないかを定期照合する。検知のみで修復はしない
（symlink 修復は link.py heal、配布スクリプト hash 照合・配置は
script-sync が担当。本モジュールでは重複実装しない）。

照合項目:
  1. HEAD vs origin/main（ahead/behind 件数）。
     fetch は認証情報を扱わない素の `git fetch -q origin main`
     （repo_sync.sync_main と同型。night-sync の App token 経路は
     使わない）。heal の 300 秒 poll で毎回 fetch しないよう
     既定 3600 秒にスロットルし、fetch 失敗・origin/main 不在は
     unknown として無音（乖離扱いしない）。
  2. 作業ツリー dirty（未コミット変更の件数と先頭パス）。
  3. symlink 3点: ~/memory/people/INDEX.md、
     ~/memory/groups/INDEX.md、~/workspace/custom-skills が
     symlink でリンク先が実在するか（heal 実行後の残存乖離）。
  4. home MEMORY.md vs build/MEMORY.<agent>.md の一致。
     agent 名が取れなければ unknown として無音。

乖離がある時だけ needs_agent=true。同一 signature（乖離種別の
集合。件数や hash の変化では変わらない）の再通知は抑止し、
既定 6 時間（heartbeat の再通知間隔と同値）経過したら再通知する。
状態は state dir（既定 ~/hooks/state/drift-check/）の
drift-state.json に保持する。正常時は drift 空・needs_agent=false。
exit code は照合が実行できれば常に 0（乖離は JSON で返す）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SYMLINK_RELS = ("memory/people/INDEX.md", "memory/groups/INDEX.md",
                "workspace/custom-skills")
STATE_NAME = "drift-state.json"
DEFAULT_FETCH_INTERVAL_SEC = 3600
DEFAULT_RENOTIFY_SEC = 6 * 3600
FETCH_TIMEOUT_SEC = 30
DIRTY_PATHS_CAP = 20


def _git(repo: Path, *args: str,
         timeout: int | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run(["git", "-C", str(repo), *args],
                              capture_output=True, text=True,
                              timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(
            args, returncode=1, stdout="", stderr=type(exc).__name__)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_origin(repo: Path, state: dict, now: float,
                 fetch_interval: int, do_fetch: bool) -> dict:
    """HEAD vs origin/main。取得不能は status=unknown（無音）。"""
    fetched = False
    if do_fetch and now - float(state.get("last_fetch_epoch") or 0) \
            >= fetch_interval:
        r = _git(repo, "fetch", "-q", "origin", "main",
                 timeout=FETCH_TIMEOUT_SEC)
        state["last_fetch_epoch"] = now
        state["fetch_ok"] = r.returncode == 0
        fetched = True
    # fetch 失敗でも origin/main ref があれば照合する。private repo
    # では認証なし fetch が常に失敗するが、auto_pull（App token）が
    # 毎時 ref を更新するため、その ref での ahead/behind/dirty 判定は
    # 有効。ref 自体が無い場合だけ下の ref-missing で unknown。
    fetch_failed = bool(do_fetch and state.get("fetch_ok") is False)
    head = _git(repo, "rev-parse", "HEAD")
    remote = _git(repo, "rev-parse", "--verify", "-q", "origin/main")
    if head.returncode != 0 or remote.returncode != 0:
        return {"status": "unknown", "reason": "ref-missing",
                "fetched": fetched}
    counts = _git(repo, "rev-list", "--left-right", "--count",
                  "HEAD...origin/main")
    if counts.returncode != 0:
        return {"status": "unknown", "reason": "rev-list-failed",
                "fetched": fetched}
    ahead, behind = (int(x) for x in counts.stdout.split())
    branch = _git(repo, "branch", "--show-current").stdout.strip()
    return {"status": "drift" if (ahead or behind) else "ok",
            "branch": branch or "(detached)",
            "head": head.stdout.strip()[:7],
            "origin_main": remote.stdout.strip()[:7],
            "ahead": ahead, "behind": behind, "fetched": fetched,
            "fetch_failed": fetch_failed}


def check_dirty(repo: Path) -> dict:
    r = _git(repo, "status", "--porcelain")
    if r.returncode != 0:
        return {"status": "unknown", "reason": "git-status-failed"}
    lines = [ln for ln in r.stdout.splitlines() if ln.strip()]
    return {"status": "drift" if lines else "ok",
            "count": len(lines),
            "paths": [ln[3:] for ln in lines[:DIRTY_PATHS_CAP]]}


def check_symlinks(home: Path) -> list[dict]:
    out = []
    for rel in SYMLINK_RELS:
        p = home / rel
        if p.is_symlink():
            status = "ok" if p.exists() else "broken-target"
            detail = {"path": rel, "status": status,
                      "target": os.readlink(p)}
        elif p.exists() or os.path.lexists(p):
            detail = {"path": rel, "status": "not-symlink"}
        else:
            detail = {"path": rel, "status": "missing"}
        out.append(detail)
    return out


def check_memory(repo: Path, home: Path, agent: str) -> dict:
    if not agent:
        return {"status": "unknown", "reason": "agent-unknown"}
    home_mem = home / "MEMORY.md"
    build_mem = repo / "build" / f"MEMORY.{agent}.md"
    if not home_mem.is_file():
        return {"status": "drift", "kind": "memory-home-missing",
                "build": str(build_mem.relative_to(repo))}
    if not build_mem.is_file():
        return {"status": "drift", "kind": "memory-build-missing",
                "build": str(build_mem.relative_to(repo))}
    home_hash, build_hash = _sha256(home_mem), _sha256(build_mem)
    if home_hash == build_hash:
        return {"status": "ok", "sha256": home_hash[:12]}
    return {"status": "drift", "kind": "memory-mismatch",
            "home_bytes": home_mem.stat().st_size,
            "build_bytes": build_mem.stat().st_size,
            "home_sha256": home_hash[:12],
            "build_sha256": build_hash[:12]}


def run_check(repo: Path, home: Path, agent: str, state_dir: Path,
              now: float | None = None,
              fetch_interval: int = DEFAULT_FETCH_INTERVAL_SEC,
              renotify_sec: int = DEFAULT_RENOTIFY_SEC,
              do_fetch: bool = True) -> dict:
    now = time.time() if now is None else now
    state_path = state_dir / STATE_NAME
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            state = {}
    except Exception:
        state = {}

    origin = check_origin(repo, state, now, fetch_interval, do_fetch)
    dirty = check_dirty(repo)
    symlinks = check_symlinks(home)
    memory = check_memory(repo, home, agent)

    drift: list[dict] = []
    unknown: list[str] = []
    if origin["status"] == "drift":
        if origin["behind"]:
            drift.append({"kind": "origin-behind",
                          "behind": origin["behind"],
                          "branch": origin["branch"]})
        if origin["ahead"]:
            drift.append({"kind": "origin-ahead",
                          "ahead": origin["ahead"],
                          "branch": origin["branch"]})
    elif origin["status"] == "unknown":
        unknown.append(f"origin:{origin['reason']}")
    if dirty["status"] == "drift":
        drift.append({"kind": "dirty", "count": dirty["count"],
                      "paths": dirty["paths"]})
    elif dirty["status"] == "unknown":
        unknown.append(f"dirty:{dirty['reason']}")
    for link in symlinks:
        if link["status"] != "ok":
            drift.append({"kind": f"symlink-{link['status']}",
                          "path": link["path"]})
    if memory["status"] == "drift":
        drift.append({k: v for k, v in memory.items() if k != "status"})
    elif memory["status"] == "unknown":
        unknown.append(f"memory:{memory['reason']}")

    # signature は乖離種別（+symlink は対象パス）の集合。件数・hash・
    # ahead/behind の増減では変わらず、作業中の一時変化で再通知しない。
    sig_src = "\n".join(sorted(
        d["kind"] + (":" + d["path"] if "path" in d else "")
        for d in drift))
    signature = (hashlib.sha256(sig_src.encode()).hexdigest()
                 if drift else "")
    needs_agent = False
    suppressed = False
    if drift:
        same = signature == state.get("signature")
        last_wake = float(state.get("last_wake_epoch") or 0)
        if same and renotify_sec > 0 and now - last_wake < renotify_sec:
            suppressed = True
        elif same and renotify_sec <= 0 and last_wake:
            suppressed = True
        else:
            needs_agent = True
            state["last_wake_epoch"] = now
    state["signature"] = signature
    state["updated_epoch"] = now
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        tmp = state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, state_path)
    except OSError:
        pass  # 状態保存失敗でも照合結果は返す（抑止は best-effort）

    return {"needs_agent": needs_agent, "suppressed": suppressed,
            "signature": signature[:12], "drift": drift,
            "unknown": unknown,
            "checks": {"origin": origin, "dirty": dirty,
                       "symlinks": symlinks, "memory": memory,
                       "script_sync": "heal内 script-sync が担当"
                                      "（重複検査しない）"}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="muse-brain 乖離検知")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--agent",
                    default=os.environ.get("MUSE_BRAIN_AGENT", ""))
    ap.add_argument("--state",
                    default=str(Path.home() / "hooks" / "state"
                                / "drift-check"))
    ap.add_argument("--fetch-interval", type=int,
                    default=int(os.environ.get(
                        "MUSE_BRAIN_DRIFT_FETCH_INTERVAL_SEC",
                        DEFAULT_FETCH_INTERVAL_SEC)))
    ap.add_argument("--renotify-sec", type=int,
                    default=DEFAULT_RENOTIFY_SEC)
    ap.add_argument("--no-fetch", action="store_true",
                    help="fetch せず既存 origin/main ref だけで照合")
    ap.add_argument("--now", type=float, default=None,
                    help="現在時刻 epoch（テスト用注入）")
    args = ap.parse_args(argv)
    out = run_check(Path(args.repo), Path(args.home), args.agent,
                    Path(args.state), now=args.now,
                    fetch_interval=args.fetch_interval,
                    renotify_sec=args.renotify_sec,
                    do_fetch=not args.no_fetch)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
