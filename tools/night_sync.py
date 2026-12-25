#!/usr/bin/env python3
"""night-sync: 夜間1回の自動同期（決定論、LLMなし）。

repo pull（App token、ff-only）→ render → heal（symlink修復）→
content-sync 差分検知。コアファイル（AGENTS/MEMORY/USER/TOOLS/SOUL/
IDENTITY）はシェル書込が runtime 禁止のため、ここでは書かず差分を
JSON で返し、hook が agent を wake して write ツールで同期させる。
ログ系（decisions/、日次ログ）は同期対象外（追記のみ、正本は各agent）。
alignment 継続 publish: 夜間job生成の
~/dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md を secret scan・
shrink guard 付きで agents/<agent>/alignment/SYNTHESIS.md へ ingest し、
pull が ff 成功（HEAD=remote main）した回だけ sync_daemon の scoped
publish（only_paths）で commit・sync PR 化する。内容は各自別で共通化
しない（共通化するのは配管のみ）。SUMMARY 注入（alignment_summary
enabled 化）は注入経路の実証が先のため対象外。

スロット判定（#51）: 固定時刻帯は config/hooks.yaml の
muse-brain-night-sync slot（daily_fixed）が正本。window_start 以降の
最初の poll で実行し、成功（差分検知完了を含む）したときだけ当日の
slot を消費する。fetch 失敗・例外は slot を消費せず、失敗を state に
記録して retry_min_interval_sec 以上あけて window_end まで同日再試行
する（最大 max_attempts 回、最終失敗のみ needs_agent=true）。
分岐（not-ff）は再試行で直らないため slot を消費して即 wake する。
初回（state も旧 last-slot も無い）は基準記録のみで遡って実行しない
（旧シェル判定と同じ。手動実行は --force）。
旧シェルの last-slot（YYYYMMDD）が当日なら移行日は再実行しない。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import load_yaml  # noqa: E402
from brain_git import git_run  # noqa: E402
from github_app import GitHubApp  # noqa: E402
import link as link_mod  # noqa: E402

CORE_KEYS = ["agents_md", "memory_index", "user_md", "tools_md",
             "soul_md", "identity_md"]
DIFF_ACTIONS = {"would-sync", "would-evacuate+sync", "skip-protected",
                "skip-shrink-guard"}
# memory_index は modes.yaml で enabled: false（自動 content-sync は
# ingest 前の home 上書きで新規記憶を消しうるため有効化しない）。
# 差分は core_diffs_no_wake に報告のみし、wake 条件には入れない
# （恒常差分で毎晩起床するのを防ぐ。同期は agent の手動
# ingest→render→write 経路）。
WAKE_EXCLUDED_KEYS = {"memory_index"}


def wake_diffs(rows: list[dict]) -> tuple[list[str], list[str]]:
    """差分行を (wake 対象, 報告のみ) に分ける純関数。"""
    diffs = [r["key"] for r in rows if r.get("action") in DIFF_ACTIONS]
    return ([k for k in diffs if k not in WAKE_EXCLUDED_KEYS],
            [k for k in diffs if k in WAKE_EXCLUDED_KEYS])
HOOK_ID = "muse-brain-night-sync"
STATE_NAME = "night-sync-state.json"
LEGACY_SLOT_NAME = "last-slot"
# 再試行で直る可能性がある失敗（slot を消費しない）。
RETRYABLE_PULL_ACTIONS = {"fetch-failed"}
# hooks.yaml が読めない場合の既定（正本と同値。読めたら正本が勝つ）。
DEFAULT_SLOT = {"kind": "daily_fixed", "timezone": "Asia/Tokyo",
                "window_start": "03:00", "window_end": "06:00",
                "retry_min_interval_sec": 2700, "max_attempts": 3}


def pull_ff(repo: Path, agent: str) -> dict:
    """App token で fetch し fast-forward のみ pull。失敗は報告のみ。"""
    app = GitHubApp(agent)
    if app.dry_run:
        return {"action": "skip-no-app", "detail": "鍵/App設定なし"}
    tok = app.token()
    url = (f"https://x-access-token" f":{tok}@github.com/"
           f"{app.repo_slug}.git")
    r = git_run(repo, "fetch", "-q", url, "main")
    if r.returncode != 0:
        return {"action": "fetch-failed", "detail": r.stderr.strip()[-300:]}
    before = git_run(repo, "rev-parse", "HEAD").stdout.strip()
    r = git_run(repo, "merge", "-q", "--ff-only", "FETCH_HEAD")
    if r.returncode != 0:
        return {"action": "not-ff", "detail": "ローカル分岐あり、手動確認",
                "head": before[:7]}
    after = git_run(repo, "rev-parse", "HEAD").stdout.strip()
    remote = git_run(repo, "rev-parse", "FETCH_HEAD").stdout.strip()
    if after != remote:
        # ローカル ahead（ff 成功でも HEAD != remote main）。
        # alignment publish が ahead 全 commit を巻き込むため clean 扱いしない。
        return {"action": "ahead", "head": after[:7],
                "remote": remote[:7],
                "detail": "ローカル ahead、publish は止める"}
    return {"action": "pulled" if after != before else "up-to-date",
            "head": after[:7]}


ALIGNMENT_SOURCE_REL = "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md"


def alignment_publish(repo: Path, home: Path, agent: str,
                      pull_action: str, publish_fn=None) -> dict:
    """夜間生成 alignment SYNTHESIS を repo へ継続 publish する。

    - 差分なし / 生成元なしは無言（action ok / skip-no-source）。
    - pull が ff 成功していない回（分岐・fetch失敗・Appなし）は
      ローカル commit を PR に巻き込む恐れがあるため ingest もしない。
    - secret ヒット・shrink guard は ingest 側で止め、needs_agent で
      wake して本人/agent に確認させる（自動では出さない）。
    """
    rel = f"agents/{agent}/alignment/SYNTHESIS.md"
    src = home / ALIGNMENT_SOURCE_REL
    if not src.is_file():
        return {"action": "skip-no-source", "path": rel}
    dest = repo / rel
    data = src.read_bytes()
    if dest.is_file() and dest.read_bytes() == data:
        return {"action": "ok", "path": rel}
    if pull_action not in {"pulled", "up-to-date"}:
        return {"action": "skip-pull-not-clean", "path": rel,
                "pull_action": pull_action, "needs_agent": True}
    import postprocess
    try:
        ingested = postprocess.ingest(repo, agent, "alignment", data)
    except ValueError as e:
        return {"action": "blocked", "path": rel, "error": str(e),
                "needs_agent": True}
    if ingested.get("blocked"):
        return {"action": "blocked", "path": rel,
                "blocked": ingested["blocked"],
                "warning": ingested.get("warning"), "needs_agent": True}
    if rel not in (ingested.get("changed") or []):
        return {"action": "ok", "path": rel}
    if publish_fn is None:
        from sync_daemon import run_cycle
        publish_fn = lambda: run_cycle(repo, agent, now=True,
                                       only_paths=[rel])  # noqa: E731
    published = publish_fn()
    return {"action": "published", "path": rel, "publish": published,
            "needs_agent": published.get("action") not in
            {"cycle-done", "skip-locked"}}


def calendar_status(repo: Path, home: Path, agent: str,
                    today: str | None = None) -> dict:
    """当日の成果（decisions/ の当日記録）があるのにカレンダー未記録なら検知。

    カレンダー index は GHA 生成のためローカルに無い場合がある。その場合は
    unknown として agent に確認・記録させる（漏れより誤起床を許容）。
    today は slot の timezone での日付（省略時はローカル日付、旧互換）。
    """
    if today is None:
        from datetime import date
        today = date.today().isoformat()
    decisions_today = 0
    dec = repo / "decisions"
    if dec.is_dir():
        for f in dec.glob("*.md"):
            if f.name != "README.md" and today in f.read_text(
                    encoding="utf-8", errors="ignore")[:2000]:
                decisions_today += 1
    index = (home / "workspace/muse-activity-calendar/index"
             / f"{today[:7]}.jsonl")
    recorded = None
    if index.is_file():
        recorded = any(today in line and agent in line
                       for line in index.read_text(
                           encoding="utf-8", errors="ignore").splitlines())
    missing = decisions_today > 0 and recorded is not True
    return {"date": today, "decisions_today": decisions_today,
            "recorded": recorded, "missing_suspected": missing}


def night_sync(repo: Path, home: Path, agent: str,
               do_pull: bool = True, today: str | None = None) -> dict:
    """1回分の同期処理（スロット判定なし）。差分検知まで行う。"""
    result: dict = {"agent": agent}
    result["pull"] = pull_ff(repo, agent) if do_pull else {"action": "skipped"}
    link_mod.render(repo, agent)
    result["heal"] = link_mod.heal(repo, home, agent)
    # コアファイルは enabled 状態によらず差分だけ検知（書込は agent）
    rows = link_mod.content_sync(repo, home, agent, dry_run=True,
                                 enable=CORE_KEYS)
    result["core"] = rows
    result["core_diffs"], result["core_diffs_no_wake"] = wake_diffs(rows)
    result["calendar"] = calendar_status(repo, home, agent, today=today)
    result["alignment"] = alignment_publish(
        repo, home, agent, result["pull"]["action"])
    result["needs_agent"] = bool(result["core_diffs"]) or \
        result["calendar"]["missing_suspected"] or \
        bool(result["alignment"].get("needs_agent")) or \
        result["pull"]["action"] in {"fetch-failed", "not-ff", "ahead"}
    return result


# --------------------------------------------------------------------------
# スロット判定（#51）
# --------------------------------------------------------------------------

def load_slot(repo: Path) -> dict:
    """config/hooks.yaml 正本から night-sync の slot 定義を読む。"""
    try:
        data = load_yaml(repo / "config" / "hooks.yaml") or {}
        for hook in data.get("hooks") or []:
            if isinstance(hook, dict) and hook.get("id") == HOOK_ID \
                    and isinstance(hook.get("slot"), dict) \
                    and hook["slot"].get("kind") == "daily_fixed":
                return {**DEFAULT_SLOT, **hook["slot"]}
    except Exception:
        pass
    return dict(DEFAULT_SLOT)


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _read_state(state_dir: Path) -> dict | None:
    path = state_dir / STATE_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_state(state_dir: Path, state: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / STATE_NAME
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def _legacy_slot_date(state_dir: Path) -> str | None:
    """旧シェル判定の last-slot（YYYYMMDD）を ISO 日付で返す。"""
    path = state_dir / LEGACY_SLOT_NAME
    if not path.is_file():
        return None
    raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return None


def decide_slot(slot: dict, state: dict | None, legacy_date: str | None,
                now: datetime, force: bool = False) -> dict:
    """実行可否を決める（純関数）。action: run / not-due / already-done /
    baseline / retry-wait / exhausted。"""
    today = now.date().isoformat()
    if force:
        return {"action": "run", "date": today, "attempt": 1,
                "reason": "force"}
    if state is None and legacy_date is None:
        # 初回は基準記録のみで遡らない（旧シェル判定と同じ）。
        return {"action": "baseline", "date": today,
                "reason": "first-run baseline"}
    if legacy_date == today and (state is None
                                 or state.get("date") != today):
        return {"action": "already-done", "date": today,
                "reason": "legacy last-slot is today"}
    if state is not None and state.get("date") == today:
        status = state.get("status")
        if status in ("done", "baseline"):
            return {"action": "already-done", "date": today,
                    "reason": f"status={status}"}
        if status == "failed":
            attempts = int(state.get("attempts") or 0)
            if attempts >= int(slot["max_attempts"]):
                return {"action": "exhausted", "date": today,
                        "attempts": attempts,
                        "reason": "max_attempts reached"}
            last = state.get("last_attempt_at")
            if last:
                try:
                    last_dt = datetime.fromisoformat(last)
                    wait_until = last_dt + timedelta(
                        seconds=int(slot["retry_min_interval_sec"]))
                    if now < wait_until:
                        return {"action": "retry-wait", "date": today,
                                "attempts": attempts,
                                "retry_after": wait_until.isoformat(),
                                "reason": "retry interval"}
                except ValueError:
                    pass
            if now.time() >= _parse_hhmm(slot["window_end"]):
                return {"action": "exhausted", "date": today,
                        "attempts": attempts,
                        "reason": "retry window ended"}
            return {"action": "run", "date": today,
                    "attempt": attempts + 1, "reason": "retry"}
    if now.time() < _parse_hhmm(slot["window_start"]):
        return {"action": "not-due", "date": today,
                "reason": f"before {slot['window_start']} "
                          f"{slot['timezone']}"}
    # window_end を過ぎていても当日の初回は実行する（VM停止等からの
    # 復帰時にその日分を落とさない。late として記録する）。
    return {"action": "run", "date": today, "attempt": 1,
            "reason": "due",
            "late": now.time() >= _parse_hhmm(slot["window_end"])}


def run_with_slot(repo: Path, home: Path, agent: str, state_dir: Path,
                  do_pull: bool = True, now: datetime | None = None,
                  force: bool = False, sync_fn=None) -> dict:
    """スロット判定つき実行。成功時のみ slot 消費、失敗は同日再試行。"""
    slot = load_slot(repo)
    tz = ZoneInfo(slot["timezone"])
    now = now.astimezone(tz) if now is not None else datetime.now(tz)
    state = _read_state(state_dir)
    decision = decide_slot(slot, state, _legacy_slot_date(state_dir),
                           now, force=force)
    base = {"agent": agent, "slot": slot, "slot_decision": decision,
            "needs_agent": False}
    if decision["action"] == "baseline":
        _write_state(state_dir, {"date": decision["date"],
                                 "status": "baseline", "attempts": 0,
                                 "last_attempt_at": now.isoformat()})
        return {**base, "action": "baseline"}
    if decision["action"] == "exhausted":
        # 再試行窓を過ぎて初めて上限到達が確定した場合は、ここで1回だけ
        # wake する（state を done にして繰り返し起床を防ぐ）。
        if state is not None and state.get("status") == "failed" \
                and not state.get("reported"):
            _write_state(state_dir, {**state, "status": "done",
                                     "exhausted": True, "reported": True})
            return {**base, "action": "exhausted", "needs_agent": True,
                    "last_error": state.get("last_error")}
        return {**base, "action": "exhausted"}
    if decision["action"] != "run":
        return {**base, "action": decision["action"]}

    attempt = int(decision.get("attempt") or 1)
    max_attempts = int(slot["max_attempts"])
    try:
        result = (sync_fn or night_sync)(
            repo, home, agent, do_pull=do_pull, today=decision["date"])
    except Exception as e:  # 例外も再試行対象。最終失敗のみ wake。
        final = attempt >= max_attempts or \
            now.time() >= _parse_hhmm(slot["window_end"])
        _write_state(state_dir, {
            "date": decision["date"],
            "status": "done" if final else "failed",
            "attempts": attempt,
            "last_attempt_at": now.isoformat(),
            "last_error": type(e).__name__,
            "exhausted": final,
        })
        return {**base, "action": "failed" if final else "retry-pending",
                "attempt": attempt,
                "error": type(e).__name__, "retry_pending": not final,
                "needs_agent": final}
    result = {**base, **result, "attempt": attempt}
    pull_action = (result.get("pull") or {}).get("action")
    if pull_action in RETRYABLE_PULL_ACTIONS and not force:
        final = attempt >= max_attempts or \
            now.time() >= _parse_hhmm(slot["window_end"])
        _write_state(state_dir, {
            "date": decision["date"],
            "status": "done" if final else "failed",
            "attempts": attempt,
            "last_attempt_at": now.isoformat(),
            "last_error": pull_action,
            "exhausted": final,
        })
        # 再試行待ちの間は wake しない（毎poll起床を防ぐ）。
        result["needs_agent"] = bool(final) or bool(result["core_diffs"]) \
            or result["calendar"]["missing_suspected"]
        result["retry_pending"] = not final
        result["action"] = "failed" if final else "retry-pending"
        return result
    # 成功（差分あり・not-ff・skip-no-app を含む）で slot 消費。
    _write_state(state_dir, {
        "date": decision["date"], "status": "done", "attempts": attempt,
        "last_attempt_at": now.isoformat(),
        "pull_action": pull_action,
        "core_diffs": result.get("core_diffs") or [],
    })
    result["action"] = "done"
    result["retry_pending"] = False
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="muse-brain night sync")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--agent", default=os.environ.get("MUSE_BRAIN_AGENT"),
                    help="agent 名（省略時は MUSE_BRAIN_AGENT）")
    ap.add_argument("--no-pull", action="store_true")
    ap.add_argument("--state-dir",
                    default=str(Path.home() / "hooks" / "state" / HOOK_ID),
                    help="スロット state 配置先")
    ap.add_argument("--force", action="store_true",
                    help="スロット判定を無視して即実行（手動確認用）")
    ap.add_argument("--now", default=None,
                    help="現在時刻の上書き ISO8601（テスト用）")
    args = ap.parse_args(argv)
    if not args.agent:
        ap.error("--agent is required (or set MUSE_BRAIN_AGENT)")
    repo = Path(args.repo).expanduser().resolve()
    home = Path(args.home).expanduser().resolve()
    state_dir = Path(args.state_dir).expanduser()
    now = datetime.fromisoformat(args.now) if args.now else None
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=ZoneInfo(load_slot(repo)["timezone"]))
    print(json.dumps(
        run_with_slot(repo, home, args.agent, state_dir,
                      do_pull=not args.no_pull, now=now,
                      force=args.force),
        ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
