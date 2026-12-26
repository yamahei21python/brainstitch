#!/usr/bin/env python3
"""brainctl: 新規設定の正規入口（変更制御層 Phase 1・最小）。

  brainctl change publish ...   # 現状の sync_daemon をラップし、必須項目を
                                # 検証 → commit trailer 付与 → publish →
                                # 段階（LOCAL_COMMIT_READY..MERGED）を返す
  brainctl change status ...    # merged commit 単位の rollout 状態（既存 status 拡張）
  brainctl rollout status ...   # 同上（別名）

publish の完了条件は PR の MERGED 到達。途中段階を「反映完了」と
呼ばない（desired は deploy clone のローカル生成で、workflow dispatch や
desired 配布待ちは無い）。認証不足は commit 前に止まる（fail-closed）。
dry-run は --dry-run 明示時のみ。debounce は既定で無視（即時反映）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import change_policy  # noqa: E402
import change_status  # noqa: E402
import publish_guard  # noqa: E402
import sync_daemon  # noqa: E402
from repo_paths import authoring_repo  # noqa: E402


def _resolve_repo(arg: str | None) -> Path:
    if arg:
        return Path(arg).expanduser().resolve()
    return authoring_repo().resolve()


def _collect_paths(repo: Path, agent: str) -> list[str]:
    if not (repo / "ownership.yaml").is_file():
        return []
    cls = sync_daemon.classify(repo, agent)
    paths: list[str] = []
    for writer, items in sorted(cls["by_writer"].items()):
        if writer == "__reject__":
            continue
        paths.extend(items)
    return sorted(set(paths))


def _load_token(token_file: str | None = None) -> str:
    """API token は argv ではなく token-file か環境変数から読む（ps 露出防止）。"""
    return change_status.load_api_token(token_file)


def _merged_shas(published: list[dict]) -> list[str]:
    out = []
    for p in published:
        if p.get("merged") and p.get("merge_commit_sha"):
            out.append(p["merge_commit_sha"])
    return out


def cmd_change_publish(args) -> int:
    env = publish_guard.load_agent_env_into_environ(
        Path(args.env_file).expanduser() if args.env_file else None)
    repo = _resolve_repo(args.repo)
    agent = args.agent or os.environ.get("MUSE_BRAIN_AGENT", "")
    if not agent:
        print(json.dumps({"error": "agent required (--agent or MUSE_BRAIN_AGENT)",
                          "stage": "LOCAL_COMMIT_READY"}))
        return 2
    paths = _collect_paths(repo, agent)
    try:
        meta = change_policy.validate_change_request(
            args.scope, args.source_kind, args.impact, args.approval,
            args.urgency, paths)
    except change_policy.PolicyError as exc:
        print(json.dumps({"error": str(exc), "code": "POLICY",
                          "paths": paths}, ensure_ascii=False))
        return 2
    result = sync_daemon.run_cycle(
        repo, agent, dry_run=args.dry_run, now=not args.debounce,
        debounce_minutes=args.debounce_minutes, change_meta=meta,
        env_file=Path(args.env_file).expanduser() if args.env_file else None)
    if result.get("action") in ("auth-missing", "publish-failed",
                                "publish-partial-merged", "validate-failed",
                                "cycle-error"):
        print(json.dumps({**result,
                          "stage": result.get("stage") or "LOCAL_COMMIT_READY",
                          "evaluated_paths": paths}, ensure_ascii=False))
        return 1
    published = result.get("published") or []
    flags = {
        "pushed": any(p.get("pushed") for p in published),
        "pr_created": any(p.get("pr_created") for p in published),
        "merged": any(p.get("merged") for p in published),
    }
    stage = publish_guard.stage_of(flags)
    merged = _merged_shas(published)
    print(json.dumps({
        "stage": stage,
        "commit": merged[-1] if merged else
        ((published[-1].get("head_sha") if published else None)),
        "paths": paths,
        "meta": meta,
        "env_loaded": env.get("loaded", []),
        "published": published,
        "reportable": publish_guard.is_complete(stage),
        "commits": [c.get("sha") for c in result.get("commits") or []],
    }, ensure_ascii=False, indent=1, default=str))
    # fail-closed: 完了（MERGED）または明示 dry-run のみ exit 0
    return 0 if (args.dry_run or stage == "MERGED") else 1


def cmd_change_status(args) -> int:
    publish_guard.load_agent_env_into_environ(
        Path(args.env_file).expanduser() if getattr(args, "env_file", None)
        else None)
    repo = _resolve_repo(args.repo)
    if args.sha:
        sha = args.sha
    else:
        change_status.fetch_origin(repo)
        sha = change_status._git_out(repo, "rev-parse", "origin/main") \
            or change_status._git_out(repo, "rev-parse", "HEAD")
    if not sha:
        print(json.dumps({"error": "target commit not found"}))
        return 1
    agents = args.agent or change_status.discover_agents(repo)
    api_base = args.api_base or os.environ.get("MUSE_BRAIN_API_BASE", "")
    token = _load_token(args.token_file)
    if not api_base or not token:
        print(json.dumps({
            "error": "API not configured (MUSE_BRAIN_API_BASE + admin/agent token)",
            "commit": sha, "rollout": "unknown"}))
        return 1
    result = change_status.rollout_status(repo, sha, agents, api_base, token)
    if args.pending:
        result["agents"] = [r for r in result["agents"]
                            if r["state"] != "materialized"]
    if not args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(result, ensure_ascii=False))
    return 0 if result["rollout"] == "complete" else 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="brainctl (変更制御層)",
                                 allow_abbrev=False)
    sub = ap.add_subparsers(dest="group", required=True)

    change = sub.add_parser("change", help="新規設定の publish / status",
                            allow_abbrev=False)
    csub = change.add_subparsers(dest="cmd", required=True)

    pub = csub.add_parser("publish",
                          help="分類必須の publish（sync_daemon ラップ）",
                          allow_abbrev=False)
    pub.add_argument("--repo", default=None)
    pub.add_argument("--agent", default=None)
    pub.add_argument("--scope", required=True, choices=change_policy.SCOPES)
    pub.add_argument("--source-kind", required=True,
                     choices=change_policy.SOURCE_KINDS)
    pub.add_argument("--impact", required=True, choices=change_policy.IMPACTS)
    pub.add_argument("--approval", required=True, choices=change_policy.APPROVALS)
    pub.add_argument("--urgency", required=True, choices=change_policy.URGENCIES)
    pub.add_argument("--env-file", default=None)
    pub.add_argument("--dry-run", action="store_true",
                     help="明示時のみ計画（commit しない）")
    pub.add_argument("--debounce", action="store_true",
                     help="15分デバウンスを守る（既定は即時 publish）")
    pub.add_argument("--debounce-minutes", type=float, default=None)
    pub.set_defaults(func=cmd_change_publish)

    def _add_status_args(parser):
        parser.add_argument("--repo", default=None)
        parser.add_argument("--sha", default=None)
        parser.add_argument("--agent", action="append", default=[])
        parser.add_argument("--api-base", default=None)
        parser.add_argument("--token-file", default=None,
                            help="admin/agent token ファイル")
        parser.add_argument("--env-file", default=None)
        parser.add_argument("--pending", action="store_true")
        parser.add_argument("--json", action="store_true")

    st = csub.add_parser("status", help="merged commit 単位の rollout 状態",
                              allow_abbrev=False)
    _add_status_args(st)
    st.set_defaults(func=cmd_change_status)

    rollout = sub.add_parser("rollout", help="rollout 状態",
                              allow_abbrev=False)
    rsub = rollout.add_subparsers(dest="cmd", required=True)
    rs = rsub.add_parser("status", help="change status と同じ",
                              allow_abbrev=False)
    _add_status_args(rs)
    rs.set_defaults(func=cmd_change_status)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
