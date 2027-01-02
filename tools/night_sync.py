#!/usr/bin/env python3
"""night-sync: 夜間1回の自動同期（決定論、LLMなし）。

repo pull（App token、ff-only）→ memory ingest 先行 → render →
heal（symlink修復）→ content-sync 差分検知。コアファイル
（AGENTS/MEMORY/USER/TOOLS/SOUL/IDENTITY）はシェル書込が runtime
禁止のため、ここでは書かず差分を JSON で返し、hook が agent を
wake して write ツールで同期させる。
ログ系（decisions/、日次ログ）は同期対象外（追記のみ、正本は各agent）。
memory ingest 先行（2026-12-25 本人選択で memory_index 全agent
enabled 化）: pull clean（ff 成功・HEAD=remote main）の回だけ home
MEMORY.md を postprocess.ingest(kind=memory) で先に取り込み（全文
archive＋直近 recent）、変更があれば scoped publish してから
render→core 差分検知する。単純上書きで runtime が home へ書いた
新規記憶を消さないため。blocked（secret・shrink guard）・pull not
clean・対象パスの作業ツリー汚れの回は ingest せず needs_agent とし、
生成物で home を上書きしない（result.memory.do_not_overwrite_home）。
alignment 継続 publish: 夜間job生成の
~/dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md を secret scan・
shrink guard 付きで agents/<agent>/alignment/SYNTHESIS.md へ ingest し、
pull が ff 成功（HEAD=remote main）した回だけ sync_daemon の scoped
publish（only_paths）で commit・sync PR 化する。内容は各自別で共通化
しない（共通化するのは配管のみ）。SUMMARY 注入（alignment_summary
enabled 化）は注入経路の実証が先のため対象外（生成物は truncate
要約で home 全文を消すため、link_sync の shrink guard でも止める）。
skills 継続 publish: runtime（muse-body）が書く home
~/config/skills.yaml を secret scan・shrink guard・YAML 検証付きで
agents/<agent>/config/skills.yaml へ ingest し、pull clean の回だけ
scoped publish する。repo→home の content-sync（skills_yaml
enabled 化）は runtime 更新の巻き戻しになるためしない。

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
from brain_git import (  # noqa: E402
    git_auth_env, git_run, github_https_url, mask_secrets,
)
from github_app import GitHubApp  # noqa: E402
import link as link_mod  # noqa: E402
from ingest_keys import INGEST_HOME_KEY  # noqa: E402

CORE_KEYS = ["agents_md", "memory_index", "user_md", "tools_md",
             "soul_md", "identity_md", "alignment_summary"]
DIFF_ACTIONS = {"would-sync", "would-evacuate+sync", "skip-protected",
                "skip-shrink-guard"}
# memory_index は 2026-12-25 本人選択で modes.yaml enabled: true
# （全agent）。ingest 先行（memory_ingest_publish）で home の新規記憶を
# 取り込んでから差分検知するため、wake 除外はしない。
WAKE_EXCLUDED_KEYS: set[str] = set()


def wake_diffs(rows: list[dict]) -> tuple[list[str], list[str]]:
    """差分行を (wake 対象, 報告のみ) に分ける純関数。

    alignment_summary の skip-shrink-guard は報告のみ: 固定パスは
    夜間job生成の全文、生成物は要約（SUMMARY.source.md）で、guard が
    上書きを止めるのが正常動作。wake しても agent に同期手段が無く
    （全文を要約で消すか要約を全文で消すかしかない）、全文の
    home→repo 追随は alignment_publish（ingest 先行）が担う。
    """
    wake, no_wake = [], []
    for r in rows:
        if r.get("action") not in DIFF_ACTIONS:
            continue
        if r["key"] in WAKE_EXCLUDED_KEYS or (
                r["key"] == "alignment_summary"
                and r.get("action") == "skip-shrink-guard"):
            no_wake.append(r["key"])
        else:
            wake.append(r["key"])
    return wake, no_wake
HOOK_ID = "muse-brain-night-sync"
STATE_NAME = "night-sync-state.json"
LEGACY_SLOT_NAME = "last-slot"
# 再試行で直る可能性がある失敗（slot を消費しない）。
# deploy-dirty は手動編集が解消されたら当日再挑戦できるよう含める。
RETRYABLE_PULL_ACTIONS = {"fetch-failed", "deploy-dirty"}
# hooks.yaml が読めない場合の既定（正本と同値。読めたら正本が勝つ）。
DEFAULT_SLOT = {"kind": "daily_fixed", "timezone": "Asia/Tokyo",
                "window_start": "03:00", "window_end": "06:00",
                "retry_min_interval_sec": 2700, "max_attempts": 3}


def pull_ff(repo: Path, agent: str, deploy: bool | None = None) -> dict:
    """App token で fetch し pull。deploy clone は origin/main へ追従する。

    token は URL・argv に載せず環境変数（http.extraHeader）で渡す。
    失敗 detail は URL 認証情報と token 値を mask_secrets で伏せる。
    deploy clone（受信用）はローカル編集を持たない前提。dirty なら上書き
    せず停止し、ahead/分岐は reset --hard で回復する。authoring clone は
    従来どおり fast-forward のみ（dirty/ahead は受信を止めない別 clone が望ましい）。
    """
    from repo_paths import dirty_paths, is_deploy_clone
    if deploy is None:
        deploy = is_deploy_clone(repo)
    if deploy and dirty_paths(repo):
        return {"action": "deploy-dirty",
                "detail": "deploy clone にローカル編集あり、上書きせず停止"}
    app = GitHubApp(agent)
    if app.dry_run:
        return {"action": "skip-no-app", "detail": "鍵/App設定なし"}
    tok = app.token()
    url = github_https_url(app.repo_slug)
    r = git_run(repo, "fetch", "-q", url, "main", env=git_auth_env(tok))
    if r.returncode != 0:
        detail = mask_secrets((r.stderr or "").strip(), (tok,))[-300:]
        return {"action": "fetch-failed", "detail": detail}
    before = git_run(repo, "rev-parse", "HEAD").stdout.strip()
    if deploy:
        r = git_run(repo, "reset", "-q", "--hard", "FETCH_HEAD")
        if r.returncode != 0:
            detail = mask_secrets((r.stderr or "").strip(), (tok,))[-300:]
            return {"action": "fetch-failed", "detail": detail}
        after = git_run(repo, "rev-parse", "HEAD").stdout.strip()
        return {"action": "reset-deploy" if after != before else "up-to-date",
                "head": after[:7]}
    # dirty 時は pull しない（auto_pull と同じ安全条件。上書き禁止）。
    from auto_pull import worktree_dirty
    dirty = worktree_dirty(repo)
    if dirty and dirty["tracked"]:
        return {"action": "skip-dirty",
                "detail": "未コミット変更あり、pull しない",
                "dirty_paths": dirty["tracked"][:20],
                "head": before[:7]}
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


# pull 後 HEAD が remote main と一致している action（ingest/publish 可）。
# reset-deploy も reset 直後で HEAD=remote main のため clean。
CLEAN_PULL_ACTIONS = {"pulled", "up-to-date", "reset-deploy"}


def publish_repo(repo: Path):
    """ingest/publish 先 clone を返す context manager。

    deploy clone は受信専用で sync_daemon が publish を拒否するため、
    deploy 実行時は deploy HEAD（=remote main）起点の一時 worktree で
    ingest/publish する。authoring clone は使わない（既存 dirty・
    behind を巻き込まない）。worktree は終了時に必ず除去し、deploy
    clone 自体は dirty 化しない。authoring clone 実行時はそのまま使う。
    """
    import contextlib
    import shutil
    import tempfile
    from repo_paths import is_deploy_clone

    @contextlib.contextmanager
    def _ctx():
        if not is_deploy_clone(repo):
            yield repo
            return
        tmp = Path(tempfile.mkdtemp(prefix="muse-brain-publish-"))
        wt = tmp / "wt"
        r = git_run(repo, "worktree", "add", "--detach", "-q",
                    str(wt), "HEAD")
        if r.returncode != 0:
            shutil.rmtree(tmp, ignore_errors=True)
            raise RuntimeError(
                "publish worktree 作成失敗: "
                + (r.stderr or "").strip()[-300:])
        try:
            yield wt
        finally:
            git_run(repo, "worktree", "remove", "--force", str(wt))
            git_run(repo, "worktree", "prune")
            shutil.rmtree(tmp, ignore_errors=True)

    return _ctx()


MEMORY_SOURCE_REL = INGEST_HOME_KEY["memory_index"]
ALIGNMENT_SOURCE_REL = INGEST_HOME_KEY["alignment_summary"]
SKILLS_SOURCE_REL = INGEST_HOME_KEY["skills_yaml"]


def _home_publish(repo: Path, home: Path, agent: str, pull_action: str,
                  source_rel: str, dest_rel: str, kind: str,
                  publish_fn=None) -> dict:
    """home が正（job/runtime 書込）のファイルを repo へ継続 publish する。

    - 差分なし / 生成元なしは無言（action ok / skip-no-source）。
    - pull が ff 成功していない回（分岐・fetch失敗・Appなし）は
      ローカル commit を PR に巻き込む恐れがあるため ingest もしない。
    - secret ヒット・shrink guard・検証失敗は ingest 側で止め、
      needs_agent で wake して本人/agent に確認させる。
    """
    src = home / source_rel
    if not src.is_file():
        return {"action": "skip-no-source", "path": dest_rel}
    dest = repo / dest_rel
    data = src.read_bytes()
    if dest.is_file() and dest.read_bytes() == data:
        return {"action": "ok", "path": dest_rel}
    if pull_action not in CLEAN_PULL_ACTIONS:
        return {"action": "skip-pull-not-clean", "path": dest_rel,
                "pull_action": pull_action, "needs_agent": True}
    import postprocess
    try:
        ingested = postprocess.ingest(repo, agent, kind, data)
    except ValueError as e:
        return {"action": "blocked", "path": dest_rel, "error": str(e),
                "needs_agent": True}
    if ingested.get("blocked"):
        return {"action": "blocked", "path": dest_rel,
                "blocked": ingested["blocked"],
                "warning": ingested.get("warning"), "needs_agent": True}
    if dest_rel not in (ingested.get("changed") or []):
        return {"action": "ok", "path": dest_rel}
    if publish_fn is None:
        from sync_daemon import run_cycle
        publish_fn = lambda: run_cycle(repo, agent, now=True,
                                       only_paths=[dest_rel])  # noqa: E731
    published = publish_fn()
    return {"action": "published", "path": dest_rel, "publish": published,
            "needs_agent": published.get("action") not in
            {"cycle-done", "skip-locked"}}


def alignment_publish(repo: Path, home: Path, agent: str,
                      pull_action: str, publish_fn=None) -> dict:
    """夜間生成 alignment SYNTHESIS を repo へ継続 publish する。"""
    return _home_publish(
        repo, home, agent, pull_action, ALIGNMENT_SOURCE_REL,
        f"agents/{agent}/alignment/SYNTHESIS.md", "alignment", publish_fn)


def skills_publish(repo: Path, home: Path, agent: str,
                   pull_action: str, publish_fn=None) -> dict:
    """runtime 書込の home config/skills.yaml を repo へ継続 publish する。

    home→repo の追随を自動化する（2026-12-25 #129）。repo→home は
    #122 で全agent enabled 化済みだが shrink guard 前提で、ingest 先行
    により runtime 更新を巻き戻さない。
    """
    return _home_publish(
        repo, home, agent, pull_action, SKILLS_SOURCE_REL,
        f"agents/{agent}/config/skills.yaml", "skills", publish_fn)


def memory_candidate_paths(agent: str) -> list[str]:
    """memory ingest が触りうる tracked パス（archive/index/recent/build）。"""
    return [f"agents/{agent}/memory/archive/MEMORY.full.md",
            f"agents/{agent}/memory/sources/index.md",
            f"agents/{agent}/memory/sources/recent.md",
            f"build/MEMORY.{agent}.md"]


def _dirty_paths(repo: Path, paths: list[str]) -> list[str] | None:
    """対象パスの作業ツリー汚れ。git で判定できない場合は None。"""
    r = git_run(repo, "status", "--porcelain", "--untracked-files=all",
                "--", *paths)
    if r.returncode != 0:
        return None
    dirty = []
    for line in r.stdout.splitlines():
        if len(line) > 3:
            dirty.append(line[3:].strip().strip('"'))
    return dirty


def memory_ingest_publish(repo: Path, home: Path, agent: str,
                          pull_action: str, publish_fn=None) -> dict:
    """home MEMORY.md を生成物上書きより先に ingest して publish する。

    - home が生成物（build）と一致すれば ingest 不要（action ok）。
    - pull が ff 成功していない回は ingest しない（alignment と同じ。
      ローカル commit / 分岐を PR に巻き込まない）。
    - 対象パスに既存の未コミット変更がある回も ingest しない
      （他 worker の作業を上書き・巻き込みしない）。
    - secret・shrink guard は ingest 側で止め、needs_agent で wake。
    - 上記いずれも do_not_overwrite_home=True を残し、生成物で home を
      上書きさせない（新規記憶の消失防止）。
    - 変更があれば alignment_publish 同様 scoped publish
      （only_paths=変更 tracked paths。build は classify 対象外だが
      変更一覧として含める）。
    """
    base = {"path": MEMORY_SOURCE_REL, "do_not_overwrite_home": False}
    src = home / MEMORY_SOURCE_REL
    if not src.is_file():
        return {**base, "action": "skip-no-source", "needs_agent": True,
                "do_not_overwrite_home": True,
                "detail": "home MEMORY.md なし。生成物で上書きしない"}
    data = src.read_bytes()
    build = repo / f"build/MEMORY.{agent}.md"
    if build.is_file() and build.read_bytes() == data:
        return {**base, "action": "ok", "needs_agent": False}
    if pull_action not in CLEAN_PULL_ACTIONS:
        return {**base, "action": "skip-pull-not-clean",
                "pull_action": pull_action, "needs_agent": True,
                "do_not_overwrite_home": True,
                "detail": "pull not clean のため ingest せず、"
                          "生成物で home を上書きしない"}
    candidates = memory_candidate_paths(agent)
    dirty = _dirty_paths(repo, candidates)
    if dirty:
        return {**base, "action": "skip-dirty-worktree",
                "dirty_paths": dirty, "needs_agent": True,
                "do_not_overwrite_home": True,
                "detail": "対象パスに未コミット変更あり。ingest せず、"
                          "生成物で home を上書きしない"}
    import postprocess
    try:
        ingested = postprocess.ingest(repo, agent, "memory", data)
    except ValueError as e:
        return {**base, "action": "blocked", "error": str(e),
                "needs_agent": True, "do_not_overwrite_home": True,
                "detail": "ingest blocked。生成物で home を上書きしない"}
    if ingested.get("blocked"):
        return {**base, "action": "blocked",
                "blocked": ingested["blocked"],
                "warning": ingested.get("warning"),
                "needs_agent": True, "do_not_overwrite_home": True,
                "detail": "ingest blocked。生成物で home を上書きしない"}
    changed = list(ingested.get("changed") or [])
    dirty_after = _dirty_paths(repo, candidates)
    if dirty_after is not None:
        changed = [p for p in candidates if p in dirty_after]
    preserved = ingested.get("preserved") or []
    if not any(not p.startswith("build/") for p in changed):
        # 変更なし、または render による build 更新のみ（build は
        # sync_daemon classify 対象外。curator 等の別経路で同期）。
        return {**base, "action": "ok", "changed": changed,
                "preserved": preserved, "needs_agent": False}
    if publish_fn is None:
        from sync_daemon import run_cycle
        publish_fn = lambda paths: run_cycle(  # noqa: E731
            repo, agent, now=True, only_paths=paths)
    published = publish_fn(changed)
    return {**base, "action": "published", "changed": changed,
            "preserved": preserved, "publish": published,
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
    if result["pull"].get("action") == "deploy-dirty":
        result["needs_agent"] = True
        result["core_diffs"] = []
        # calendar 確認は dirty でも実行する（run_with_slot 側が
        # result["calendar"] を参照するため、欠けると KeyError で
        # 再試行判定ごと落ちる）。
        result["calendar"] = calendar_status(repo, home, agent,
                                             today=today)
        return result
    # ingest → render → core diff 検知の順序（home 新規記憶を先に取り込む）
    # deploy clone 実行時は一時 publish worktree で ingest/publish し、
    # deploy 自体を dirty 化しない（publish_repo 参照）。
    with publish_repo(repo) as pub_repo:
        result["memory"] = memory_ingest_publish(
            pub_repo, home, agent, result["pull"]["action"])
        # alignment も ingest 先行: render/heal より前に home 全文を
        # 取り込む。後回しだと古い生成物で新しい home を巻き戻す。
        result["alignment"] = alignment_publish(
            pub_repo, home, agent, result["pull"]["action"])
        # skills も ingest 先行（home→repo 継続 publish、#129）。
        # render/heal/core 差分検知より前に取り込み、古い repo 側で
        # runtime 書込の home を巻き戻す経路を残さない。
        result["skills"] = skills_publish(
            pub_repo, home, agent, result["pull"]["action"])
    if do_pull and any(result[k].get("action") == "published"
                       for k in ("memory", "alignment", "skills")):
        # publish で remote main が進んだ分を deploy へ取り込んでから
        # render/core 差分検知する（古い生成物で差分を誤検知しない）。
        result["pull_after_publish"] = pull_ff(repo, agent)
    link_mod.render(repo, agent)
    result["heal"] = link_mod.heal(repo, home, agent)
    # コアファイルは enabled 状態によらず差分だけ検知（書込は agent）
    rows = link_mod.content_sync(repo, home, agent, dry_run=True,
                                 enable=CORE_KEYS)
    result["core"] = rows
    result["core_diffs"], result["core_diffs_no_wake"] = wake_diffs(rows)
    result["calendar"] = calendar_status(repo, home, agent, today=today)
    result["needs_agent"] = bool(result["core_diffs"]) or \
        result["calendar"]["missing_suspected"] or \
        bool(result["memory"].get("needs_agent")) or \
        bool(result["alignment"].get("needs_agent")) or \
        bool(result["skills"].get("needs_agent")) or \
        result["pull"]["action"] in {"fetch-failed", "not-ff", "ahead",
                                     "skip-dirty"}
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
        # ただし deploy-dirty は人手の解消が必要なので即 wake する。
        result["needs_agent"] = bool(final) \
            or bool(result.get("core_diffs")) \
            or bool((result.get("calendar") or {})
                    .get("missing_suspected")) \
            or pull_action == "deploy-dirty"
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
