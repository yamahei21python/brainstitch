"""sync_daemon（DESIGN §5.4 reject / §5.5、FR-6/FR-7）。

排他ロック内で: postprocess → 帰属判定（1パス1writer）→ reject →
pre-commit validate → writer別 commit → レーン振り分け → publish。
--dry-run では commit/push しない。常駐ループは --watch（既定は1サイクル）。

デバウンス held pending の flush 経路:
- 定期: --watch の各サイクル（新規 commit が無いサイクル含む）で窓満了を
  判定し、満了していれば held 全件を publish する。常駐が定期トリガー。
- 明示: --flush-pending（窓を待たず held 全件を即 publish。1回実行用。
  --now は新規 commit も含め即時化する点が同じで、held のみの明示
  flush として --flush-pending を使う）。
- scoped publish（only_paths、alignment 継続 publish 等）は held を
  巻き込まない: 自分の commit だけを即 publish し、held pending と
  窓はそのまま残す（上記の定期・明示 flush で別途流れる）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, default_state_dir, effective_ownership, evacuate,
    lane_for_paths, load_yaml, repo_lock, writer_for_path,
)
from github_app import GitHubApp  # noqa: E402
from quarantine import Quarantine  # noqa: E402
from repo_sync import _git, ensure_git_identity, publish, reconcile  # noqa: E402,F401
from validate import validate_repo  # noqa: E402
import change_policy  # noqa: E402
import publish_guard  # noqa: E402


def changed_paths(repo: Path) -> list[tuple[str, str]]:
    """(status, path) 一覧。untracked は '??'。"""
    # --untracked-files=all が無いと新規dir配下の書込が畳まれて見落とす
    out = _git(repo, "status", "--porcelain", "--untracked-files=all").stdout
    rows = []
    for line in out.splitlines():
        if len(line) > 3:
            rows.append((line[:2], line[3:].strip().strip('"')))
    return rows


def classify(repo: Path, agent: str,
             only_paths: list[str] | None = None) -> dict:
    """変更を writer へ帰属する。human 所有は skip、未帰属は警告対象。

    only_paths 指定時はそのパスだけを対象にする（alignment 継続 publish
    のように、他の未コミット変更を巻き込まず1系統だけ出す用途）。
    """
    writers = effective_ownership(repo, agent)
    by_writer: dict[str, list[str]] = {}
    human, unattributed = [], []
    for status, path in changed_paths(repo):
        if only_paths is not None and path not in only_paths:
            continue
        if path.startswith("build/"):
            continue
        writer = writer_for_path(writers, path)
        if writer is None:
            # human 所有（daemon は commit しない）か未帰属か
            from brain_common import glob_match
            human_spec = writers.get("human", {})
            if any(glob_match(p, path) for p in human_spec.get("allow", [])) and \
                    not any(glob_match(p, path) for p in human_spec.get("exclude", [])):
                human.append(path)
            else:
                unattributed.append(path)
            continue
        designated = writers[writer].get("designated")
        if designated and designated not in (agent, "TBD"):
            by_writer.setdefault("__reject__", []).append(path)
            continue
        by_writer.setdefault(writer, []).append(path)
    return {"by_writer": by_writer, "human": human, "unattributed": unattributed}


def reject_paths(repo: Path, paths: list[str], backup_root: Path,
                 dry_run: bool = False) -> list[str]:
    """担当外書き込みを退避＋HEAD 復元（DESIGN §5.4）。"""
    done = []
    for rel in paths:
        path = repo / rel
        if dry_run:
            done.append(rel)
            continue
        if path.is_file():
            evacuate(path, backup_root, "rejected", rel)
        tracked = _git(repo, "ls-files", "--error-unmatch", rel,
                       check=False).returncode == 0
        if tracked:
            _git(repo, "restore", "--worktree", "--", rel)
        elif path.exists():
            path.unlink()
        done.append(rel)
    return done


DEBOUNCE_STATE = "sync-daemon-state.json"


def _debounce_minutes(repo: Path, override: float | None) -> float:
    if override is not None:
        return override
    cfg_path = repo / "config" / "brain.yaml"
    cfg = (load_yaml(cfg_path) if cfg_path.is_file() else None) or {}
    return float(cfg.get("sync_debounce_minutes", 15))


def load_debounce_state(state_dir: Path) -> dict:
    """永続化されたデバウンス窓を読む。壊れていれば空として扱う。"""
    path = state_dir / DEBOUNCE_STATE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("pending"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"window_started_at": None, "pending": [], "last_publish_at": None}


def save_debounce_state(state_dir: Path, state: dict) -> None:
    atomic_write(state_dir / DEBOUNCE_STATE,
                 json.dumps(state, ensure_ascii=False).encode())


def debounce_decision(state: dict, new_sync: list[dict], now_epoch: float,
                      debounce_minutes: float, force: bool = False) -> dict:
    """窓の判定（純関数）。publish すべき commit 列と新 state を返す。

    窓は最初の pending commit 時刻から固定（後続 commit で延長しない）。
    force（--now）か窓満了で pending 全件を publish 対象にする。
    """
    pending = list(state.get("pending") or []) + list(new_sync)
    started = state.get("window_started_at")
    if pending and started is None:
        started = now_epoch
    due = bool(pending) and (force or debounce_minutes <= 0
                             or now_epoch - started >= debounce_minutes * 60)
    if due:
        return {"publish": pending, "held": [],
                "state": {"window_started_at": None, "pending": [],
                          "last_publish_at": now_epoch}}
    return {"publish": [], "held": pending,
            "state": {"window_started_at": started, "pending": pending,
                      "last_publish_at": state.get("last_publish_at")},
            "window_ends_at": (started + debounce_minutes * 60
                               if started is not None else None)}


def commit_trailer_text(meta: dict | None, writer: str, agent: str) -> str:
    """commit body。変更制御 trailer を Writer/Agent の後に付ける。"""
    lines = [f"Writer: {writer}", f"Agent: {agent}"]
    for key, value in change_policy.trailers_for(meta).items():
        lines.append(f"{key}: {value}")
    return "\n".join(lines)


def run_cycle(repo: Path, agent: str = "example-agent", dry_run: bool = False,
              now: bool = False, backup_root: Path | None = None,
              state_dir: Path | None = None,
              debounce_minutes: float | None = None,
              now_epoch: float | None = None,
              only_paths: list[str] | None = None,
              flush_pending: bool = False,
              change_meta: dict | None = None,
              env_file: Path | None = None) -> dict:
    state_dir = state_dir or default_state_dir()
    backup_root = backup_root or (Path.home() / "backups")
    from repo_paths import is_deploy_clone
    if change_meta is not None:
        # 入口（brainctl）を迂回して呼ばれても policy を再検証する
        try:
            change_meta = change_policy.validate_change_request(
                change_meta.get("scope"), change_meta.get("source_kind"),
                change_meta.get("impact"), change_meta.get("approval"),
                change_meta.get("urgency"), None)
        except change_policy.PolicyError as exc:
            return {"action": "policy-failed", "code": "POLICY",
                    "error": str(exc)}
    if is_deploy_clone(repo):
        # deploy clone は受信専用。ここで commit すると origin/main と分岐する。
        return {"action": "deploy-clone-refused",
                "error": "deploy clone is receive-only; publish from the authoring clone"}
    if not dry_run:
        # commit 前に認証 preflight（不足なら commit を1つも作らない）。
        # agent.env を読み込んでから strict 構築し、暗黙 dry-run へ落とさない。
        publish_guard.load_agent_env_into_environ(env_file)
        try:
            app = GitHubApp(agent, dry_run=False, strict=True)
        except Exception as exc:
            return {"action": "auth-missing", "code": "AUTH_MISSING",
                    "error": str(exc), "committed": False}
    else:
        app = GitHubApp(agent, dry_run=True)
    with repo_lock(state_dir / "muse-repo.lock") as locked:
        if locked is None:
            return {"action": "skip-locked"}
        cls = classify(repo, agent, only_paths=only_paths)
        rejected = reject_paths(repo, cls["by_writer"].pop("__reject__", []),
                                backup_root, dry_run)
        quarantine = Quarantine(state_dir)
        quarantined = set(quarantine.quarantined_paths())
        base_sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
        commits = []
        # 先に全 writer の変更を確定させてから 1 回だけ validate する。
        # （validate は作業ツリーを見るため commit 前後で結果は同じ。
        #  途中の writer で失敗して先行 commit を取り残す状態を作らない）
        groups = []
        for writer, paths in sorted(cls["by_writer"].items()):
            paths = [p for p in paths
                     if str((repo / p).resolve()) not in quarantined]
            if paths:
                groups.append((writer, paths))
        if not dry_run and groups:
            vres = validate_repo(repo, agent=agent)
            if vres.errors:
                return {"action": "validate-failed", "errors": vres.errors,
                        "rejected": rejected, "commits": []}
        for writer, paths in groups:
            lane = (change_policy.lane_for_change(paths, change_meta)
                    if change_meta else lane_for_paths(paths))
            subject = f"{writer}: update {len(paths)} file(s)"
            trailers = change_policy.trailers_for(change_meta)
            if dry_run:
                commits.append({"sha": "dry-run", "subject": subject,
                                "writer": writer, "agent": agent,
                                "paths": paths, "lane": lane,
                                "trailers": trailers})
                continue
            # identity 無し clone でも commit できるよう bot identity を補完
            ensure_git_identity(repo, agent)
            _git(repo, "add", "--", *paths)
            _git(repo, "commit", "-m", subject, "-m",
                 commit_trailer_text(change_meta, writer, agent))
            sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
            commits.append({"sha": sha, "subject": subject, "writer": writer,
                            "agent": agent, "paths": paths, "lane": lane,
                            "trailers": trailers})
        published = []
        sync_commits = [c for c in commits if c["lane"] == "sync"]
        review_commits = [c for c in commits if c["lane"] == "review"]
        # 15分デバウンス（§5.5）: 窓は state file に永続化し再起動で消えない。
        # dry-run では state を書かず、判定だけ返す。
        epoch = time.time() if now_epoch is None else now_epoch
        minutes = _debounce_minutes(repo, debounce_minutes)
        state = load_debounce_state(state_dir)
        if only_paths is not None:
            # scoped publish: held pending を巻き込まず、自分の sync
            # commit だけ即 publish する。held と窓は state に残し、
            # 定期（--watch）/明示（--flush-pending）flush に委ねる。
            decision = {"publish": sync_commits,
                        "held": list(state.get("pending") or []),
                        "state": state}
        else:
            decision = debounce_decision(
                state, sync_commits, epoch, minutes,
                force=now or flush_pending)
        try:
            if decision["publish"]:
                published.append(publish(repo, decision["publish"], "sync",
                                         agent, app, dry_run=dry_run))
            for c in review_commits:
                published.append(publish(repo, [c], "review", agent, app,
                                         dry_run=dry_run))
        except publish_guard.PublishError as exc:
            # 段階別 rollback（失敗した段階で副作用が違う）:
            #   LOCAL_COMMIT_READY: push 前 → ローカル commit を巻き戻す
            #   PUSHED            : push 後・PR 作成前 → 孤児 branch を削除し
            #                        ローカルも巻き戻す
            #   PR_CREATED        : PR 作成後 → branch/PR を残して needs-human
            #   MERGED            : 一部マージ済み → 巻き戻さず reconcile 報告
            stage = getattr(exc, "stage", None) or "LOCAL_COMMIT_READY"
            rank = publish_guard.STAGE_RANK.get(stage, 0)
            branch = getattr(exc, "branch", None)
            any_merged = any(p.get("merged") for p in published)
            partial = any_merged or stage == "MERGED"
            orphan = None
            rolled_back = False
            reconcile_result = None
            needs_human = partial
            if stage == "MERGED":
                action = "publish-partial-merged"
                needs_human = True
                if not dry_run:
                    try:
                        reconcile_result = reconcile(repo, dry_run=False,
                                                     deploy=False)
                    except Exception as rexc:  # 報告用に握る（巻き戻さない）
                        reconcile_result = {"action": "reconcile-error",
                                            "error": type(rexc).__name__}
                else:
                    reconcile_result = {"action": "dry-run"}
            elif rank >= publish_guard.STAGE_RANK["PR_CREATED"]:
                # PR は remote に残す（人間が判断・クローズする）。
                action = "publish-failed"
                needs_human = True
            else:
                action = "publish-failed"
                if rank >= publish_guard.STAGE_RANK["PUSHED"] and branch \
                        and not dry_run and not app.dry_run:
                    orphan = publish_guard.delete_remote_branch(app, branch)
                    if not orphan.get("deleted"):
                        needs_human = True
                # 既に別レーンが merge 済みならローカル commit を触らない。
                if not any_merged and not dry_run and base_sha:
                    r = _git(repo, "reset", "--mixed", base_sha, check=False)
                    rolled_back = r.returncode == 0
                    if not rolled_back:
                        needs_human = True
            return {"action": action, "code": exc.code,
                    "error": str(exc), "stage": stage,
                    "needs_human": needs_human, "partial_merged": partial,
                    "committed": bool(commits),
                    "rolled_back": rolled_back, "orphan_branch": orphan,
                    "branch": branch, "pr": getattr(exc, "pr", None),
                    "reconcile": reconcile_result,
                    "commits": [c["sha"] for c in commits],
                    "rejected": rejected, "published": published}
        if not dry_run and only_paths is None:
            save_debounce_state(state_dir, decision["state"])
        return {"action": "cycle-done", "commits": commits,
                "published": published, "rejected": rejected,
                "debounce": {"held": [c["sha"] for c in decision["held"]],
                             "scoped": only_paths is not None,
                             "flush_pending": flush_pending,
                             "window_ends_at": decision.get("window_ends_at"),
                             "minutes": minutes},
                "human_skip": cls["human"], "unattributed": cls["unattributed"],
                "app_dry_run": app.dry_run}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="sync daemon（1サイクル既定）")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--now", action="store_true", help="デバウンス無視で即時")
    ap.add_argument("--flush-pending", action="store_true",
                    help="held pending を窓を待たず即 publish（明示flush）")
    ap.add_argument("--watch", action="store_true", help="常駐ループ")
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--debounce-minutes", type=float, default=None,
                    help="既定は config/brain.yaml の sync_debounce_minutes")
    ap.add_argument("--max-cycles", type=int, default=0,
                    help="--watch の上限サイクル数（0=無制限、テスト用）")
    ap.add_argument("--scope", default=None,
                    help="変更制御 trailer: all_agents|agent|project|local|private")
    ap.add_argument("--source-kind", default=None,
                    help="explicit_user|agent_inference|background_learning|mechanical_sync")
    ap.add_argument("--impact", default=None,
                    help="reversible_preference|normal|permanent_rule|personality|security")
    ap.add_argument("--approval", default=None, help="auto|human|proposal")
    ap.add_argument("--urgency", default=None, help="immediate|normal|low")
    ap.add_argument("--env-file", default=None, help="agent.env パス上書き")
    args = ap.parse_args(argv)
    change_meta = None
    if any((args.scope, args.source_kind, args.impact, args.approval,
            args.urgency)):
        try:
            change_meta = change_policy.validate_change_request(
                args.scope, args.source_kind, args.impact,
                args.approval, args.urgency)
        except change_policy.PolicyError as exc:
            print(json.dumps({"error": str(exc), "code": "POLICY"},
                             ensure_ascii=False))
            return 2
    env_file = Path(args.env_file).expanduser() if args.env_file else None
    cycles = 0
    while True:
        try:
            result = run_cycle(Path(args.repo), args.agent,
                               dry_run=args.dry_run, now=args.now,
                               debounce_minutes=args.debounce_minutes,
                               flush_pending=args.flush_pending,
                               change_meta=change_meta, env_file=env_file)
        except Exception as e:  # 常駐は1サイクルの失敗で死なない
            result = {"action": "cycle-error", "error": str(e)}
            if not args.watch:
                print(json.dumps(result, ensure_ascii=False, default=str))
                return 1
        print(json.dumps(result, ensure_ascii=False, default=str), flush=True)
        cycles += 1
        failed = result.get("action") in (
            "auth-missing", "publish-failed", "publish-partial-merged",
            "validate-failed", "policy-failed", "deploy-clone-refused",
            "cycle-error") or bool(result.get("needs_human"))
        if not args.watch or (args.max_cycles and cycles >= args.max_cycles):
            return 1 if failed else 0
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
