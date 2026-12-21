"""curate.py: 決定論 curator（DESIGN §5.8、FR-5）。LLM・外部APIなし。

inbox 処理・昇格/失効判定・entity 楽観ロック・index 生成。
--dry-run では書き込み・commit・push を行わない。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, contained_path, default_state_dir, dump_frontmatter, is_slug,
    is_ulid, load_yaml, new_ulid, now_utc_iso, parse_frontmatter, parse_utc,
    repo_lock, slug_path,
)
from github_app import GitHubApp, notify_issue  # noqa: E402
from validate import load_approvals, promotion_ok, Result, validate_repo  # noqa: E402

VERSION = "0.1.0"


def _fact_path(repo: Path, topic: str, created_at: str, fid: str) -> Path:
    month = created_at[:7] if len(created_at) >= 7 else "unknown"
    if not is_slug(topic):
        raise ValueError(f"invalid topic slug: {topic!r}")
    return contained_path(repo, f"memory/facts/{topic}/{month}/{fid}.md")


def _load_facts(repo: Path) -> dict:
    facts = {}
    base = repo / "memory" / "facts"
    if base.is_dir():
        for path in sorted(base.rglob("*.md")):
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
            if meta and is_ulid(meta.get("id")):
                facts[meta["id"]] = {"meta": meta, "body": body, "path": path}
    return facts


def _save_fact(entry) -> None:
    data = dump_frontmatter(entry["meta"], entry["body"]).encode()
    # 内容が同じなら書かない（全 fact の mtime churn と無意味な diff 回避。
    # 中央実行の「変更がある時だけ commit」判定を実変更に寄せる）。
    if entry["path"].is_file() \
            and entry["path"].read_bytes() == data:
        return
    atomic_write(entry["path"], data)


def deprecate_ok(fact: dict, payload: dict, facts: dict, approvals: dict,
                 now: datetime) -> tuple[bool, str]:
    """deprecate 機械検証（DESIGN §3.2.1）。"""
    reason = payload.get("reason")
    if reason == "superseded":
        target_id = payload.get("superseded_by")
        target = facts.get(target_id)
        if target is None or target["meta"].get("tier") != "confirmed":
            return False, "superseded_by must exist and be confirmed"
        if target_id == fact.get("id"):
            return False, "self supersede"
        # 循環検出
        seen, cur = set(), target
        while cur is not None:
            nxt = cur["meta"].get("supersedes")
            if nxt in seen or nxt == fact.get("id"):
                return False, "supersede cycle"
            seen.add(nxt)
            cur = facts.get(nxt) if nxt else None
        return True, "superseded"
    if reason == "expired":
        valid_until = parse_utc(fact.get("valid_until"))
        if valid_until is not None and valid_until <= now:
            return True, "expired"
        return False, "valid_until not reached"
    if reason in ("falsified", "duplicate"):
        ref = payload.get("approval_ref")
        data = approvals.get(ref) if isinstance(ref, str) else None
        if data and data.get("approved_by") == "human" and \
                data.get("kind") in ("deprecate_approval", "user_confirmation") and \
                str(fact.get("id")) in [str(r) for r in data.get("subject_refs") or []]:
            return True, "human approval"
        return False, "falsified/duplicate requires human approval file"
    return False, f"unknown reason {reason!r}"


def process_inbox(repo: Path, dry_run: bool = False, limit: int = 200,
                  now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    res = Result()
    approvals = load_approvals(repo, res)
    facts = _load_facts(repo)
    log: list[str] = []
    processed = 0
    rejected = 0
    inbox_files = sorted((repo / "agents").glob("*/inbox/*.json")) \
        if (repo / "agents").is_dir() else []
    pending = len(inbox_files)
    for path in inbox_files[:limit]:
        rel = path.relative_to(repo).as_posix()
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            payload = item.get("payload") or {}
            kind = item.get("kind")
            if payload.get("sensitivity") == "restricted":
                raise ValueError("restricted not allowed")
            if kind == "fact_proposal":
                _fact_proposal(repo, item, payload, facts, log, dry_run)
            elif kind == "evidence_add":
                _evidence_add(payload, facts, log)
            elif kind == "promotion_request":
                entry = facts.get(payload.get("fact_id"))
                if entry is None:
                    raise ValueError("fact not found")
                ok, why = promotion_ok(entry["meta"], approvals)
                if not ok:
                    raise ValueError(f"promotion rejected: {why}")
                entry["meta"]["tier"] = "confirmed"
                entry["meta"]["updated_at"] = now_utc_iso()
                log.append(f"promoted {payload['fact_id']}")
            elif kind == "deprecate_request":
                entry = facts.get(payload.get("fact_id"))
                if entry is None:
                    raise ValueError("fact not found")
                ok, why = deprecate_ok(entry["meta"], payload, facts, approvals, now)
                if not ok:
                    raise ValueError(f"deprecate rejected: {why}")
                entry["meta"]["tier"] = "deprecated"
                entry["meta"]["invalid_at"] = now_utc_iso()
                entry["meta"]["updated_at"] = now_utc_iso()
                log.append(f"deprecated {payload['fact_id']} ({why})")
            elif kind == "entity_proposal":
                _entity_proposal(repo, payload, facts, log, dry_run)
            elif kind == "topic_proposal":
                _topic_proposal(repo, payload, log, dry_run)
            else:
                raise ValueError(f"unknown kind {kind!r}")
            processed += 1
        except Exception as e:
            rejected += 1
            log.append(f"reject {rel}: {e}")
        if not dry_run:
            path.unlink(missing_ok=True)
    # 失効・supersedes 解決
    for fid, entry in facts.items():
        meta = entry["meta"]
        if meta.get("tier") == "deprecated":
            continue
        valid_until = parse_utc(meta.get("valid_until"))
        if valid_until is not None and valid_until <= now:
            meta["tier"] = "deprecated"
            meta["invalid_at"] = now_utc_iso()
            meta["updated_at"] = now_utc_iso()
            log.append(f"expired {fid}")
    # 今回処理しなかった分（limit 超過）だけが残件。reject 分も
    # inbox からは消えるため pending には数えない。
    remaining = max(pending - min(pending, limit), 0)
    if not dry_run:
        for entry in facts.values():
            _save_fact(entry)
        _regenerate_index(repo, facts, remaining,
                          processed=processed, rejected=rejected)
    return {"processed": processed, "rejected": rejected,
            "pending": pending, "remaining": remaining, "log": log,
            "facts": {fid: e["meta"].get("tier") for fid, e in facts.items()}}


def _fact_proposal(repo, item, payload, facts, log, dry_run):
    ev = payload.get("evidence")
    if not isinstance(ev, dict) or ev.get("hash_verified") is not True:
        raise ValueError("evidence with hash_verified=true required")
    existing_sources = {e.get("source_id") for f in facts.values()
                        for e in f["meta"].get("evidence") or []}
    if ev.get("source_id") in existing_sources:
        log.append(f"skip duplicate source_id {ev.get('source_id')}")
        return
    fid = new_ulid()
    created = item.get("created_at") or now_utc_iso()
    topic = payload.get("project") or "general"
    meta = {
        "id": fid, "claim": payload.get("claim"), "kind": payload.get("kind", "fact"),
        "tier": "tentative", "sensitivity": payload.get("sensitivity", "public_to_agents"),
        "pii_class": payload.get("pii_class", "none"),
        "approval_ref": payload.get("approval_ref"),
        "valid_until": payload.get("valid_until"),
        "invalid_at": None,
        "supersedes": payload.get("supersedes"),
        "evidence": [ev], "evidence_count": 1,
        "tags": payload.get("tags") or [], "project": payload.get("project"),
        "created_at": created, "updated_at": created,
    }
    path = _fact_path(repo, topic, created, fid)
    facts[fid] = {"meta": meta, "body": payload.get("body", ""), "path": path}
    log.append(f"fact created {fid} (tentative)")


def _evidence_add(payload, facts, log):
    entry = facts.get(payload.get("fact_id"))
    if entry is None:
        raise ValueError("fact not found")
    ev = payload.get("evidence") or {}
    if ev.get("hash_verified") is not True:
        raise ValueError("hash_verified false evidence rejected")
    existing = entry["meta"].get("evidence") or []
    if any(e.get("source_id") == ev.get("source_id") for e in existing):
        log.append("skip duplicate evidence source_id")
        return
    if any(e.get("origin_key") == ev.get("origin_key")
           and e.get("source_kind") == ev.get("source_kind") for e in existing):
        log.append("skip duplicate origin_key+source_kind")
        return
    existing.append(ev)
    entry["meta"]["evidence"] = existing
    entry["meta"]["evidence_count"] = len(existing)
    entry["meta"]["updated_at"] = now_utc_iso()
    log.append(f"evidence added to {payload['fact_id']}")


def _entity_proposal(repo, payload, facts, log, dry_run):
    slug = payload.get("slug")
    etype = payload.get("type", "person")
    sub = "people" if etype == "person" else "groups"
    path = slug_path(repo / "memory" / "entities" / sub, slug)
    fields = payload.get("fields") or {}
    if path.is_file():
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        if meta is None or payload.get("base_revision") != meta.get("revision"):
            raise ValueError("base_revision mismatch (楽観ロック reject)")
        revision = meta["revision"] + 1
        eid = meta["id"]
    else:
        if payload.get("base_revision") not in (None, 0):
            raise ValueError("create-if-absent: base_revision must be null")
        revision, eid = 1, payload.get("entity_id") or new_ulid()
    confirmed = [fid for fid in fields.get("facts") or []
                 if facts.get(fid, {}).get("meta", {}).get("tier") == "confirmed"]
    meta = {"id": eid, "type": etype, "name": fields.get("name"),
            "display_name": fields.get("display_name"),
            "aliases": fields.get("aliases") or [], "role": fields.get("role"),
            "priority": fields.get("priority", 0), "summary": fields.get("summary"),
            "facts": confirmed, "revision": revision, "updated_at": now_utc_iso()}
    if not dry_run:
        atomic_write(path, dump_frontmatter(meta, payload.get("body", "")).encode())
    log.append(f"entity {sub}/{slug} revision {revision}")


def _topic_proposal(repo, payload, log, dry_run):
    slug = payload.get("topic_slug")
    path = slug_path(repo / "memory" / "topics" / "projects", slug)
    content = payload.get("content") or ""
    if len(content) > 8000:
        raise ValueError("topic content >8000 chars")
    if path.is_file():
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        current = (meta or {}).get("revision", 0)
        if payload.get("base_revision") != current:
            raise ValueError("base_revision mismatch")
        revision = current + 1
    else:
        revision = 1
    if not dry_run:
        atomic_write(path, dump_frontmatter(
            {"slug": slug, "revision": revision, "updated_at": now_utc_iso()},
            content).encode())
    log.append(f"topic {slug} revision {revision}")


def _regenerate_index(repo: Path, facts: dict, inbox_pending: int,
                      processed: int = 0, rejected: int = 0) -> None:
    index = repo / "index"
    index.mkdir(parents=True, exist_ok=True)
    rows = []
    tentative = []
    counts = {"tentative": 0, "confirmed": 0, "deprecated": 0}
    for fid in sorted(facts):
        meta = facts[fid]["meta"]
        tier = meta.get("tier", "tentative")
        counts[tier] = counts.get(tier, 0) + 1
        rows.append(json.dumps({"id": fid, "tier": tier,
                                "claim": meta.get("claim"),
                                "project": meta.get("project")},
                               ensure_ascii=False))
        if tier == "tentative":
            ev = (meta.get("evidence") or [{}])[0]
            tentative.append(f"- {fid}: {meta.get('claim')} "
                             f"(excerpt: {ev.get('excerpt', '')} / "
                             f"source: {ev.get('source_id', '')})")
    atomic_write(index / "facts.jsonl",
                 ("\n".join(rows) + "\n" if rows else "").encode())
    atomic_write(index / "manifest.json", json.dumps(
        {"facts_total": len(facts), **counts}, ensure_ascii=False).encode())
    atomic_write(index / "tentative.md",
                 ("# tentative 一覧（curator 生成）\n\n"
                  + ("\n".join(tentative) if tentative else "（なし）") + "\n").encode())
    # 実数を記録する（旧実装は processed: 0 固定だった）。
    # last_run は毎回更新されるため、他に変更が無くてもこのファイルだけは
    # diff になる（中央実行の proof-of-life として意図的に残す）。
    atomic_write(index / "curator-status.json", json.dumps(
        {"last_run": now_utc_iso(), "inbox_pending": max(inbox_pending, 0),
         "processed": processed, "rejected": rejected,
         "facts_total": len(facts), **counts,
         "version": VERSION}).encode())
    _regenerate_people_index(repo, facts)


def _regenerate_people_index(repo: Path, facts: dict) -> None:
    entities = []
    base = repo / "memory" / "entities" / "people"
    if base.is_dir():
        for path in sorted(base.glob("*.md")):
            meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
            if meta:
                # entity.facts を confirmed のみで再計算（§3.3）
                confirmed = [fid for fid in meta.get("facts") or []
                             if facts.get(fid, {}).get("meta", {}).get("tier") == "confirmed"]
                if confirmed != (meta.get("facts") or []):
                    meta["facts"] = confirmed
                    _, body = parse_frontmatter(path.read_text(encoding="utf-8"))
                    atomic_write(path, dump_frontmatter(meta, body).encode())
                entities.append((path.stem, meta))
    entities.sort(key=lambda kv: (-(kv[1].get("priority") or 0),
                                  -len(kv[1].get("facts") or []),
                                  kv[1].get("name") or ""))
    lines = ["# PEOPLE_INDEX（curator 生成・上位20）", ""]
    for slug, meta in entities[:20]:
        lines.append(f"- {meta.get('display_name') or meta.get('name')} ({slug})"
                     f" — {meta.get('summary') or ''}")
    atomic_write(repo / "memory" / "entities" / "PEOPLE_INDEX.md",
                 ("\n".join(lines) + "\n").encode())


def publish_after_curate(repo: Path, agent: str = "example-agent",
                         publish: bool = False,
                         state_dir: Path | None = None) -> dict:
    """処理結果を daemon 経路で commit/publish する（NOTES 8）。

    既定は dry-run 計画のみ。publish=True の明示時のみ実 publish し、
    その場合も App 鍵が無い環境では daemon 側が dry-run に落ちる。
    curator の変更は即時 publish（--now 相当、デバウンス対象外）。
    """
    from sync_daemon import run_cycle
    return run_cycle(repo, agent, dry_run=not publish, now=True,
                     state_dir=state_dir)


def tentative_review_issue(repo: Path, agent: str = "example-agent",
                           publish: bool = False,
                           state_dir: Path | None = None,
                           now: datetime | None = None) -> dict:
    """tentative 週次棚卸し Issue（DESIGN: 週次 tentative-review）。

    tentative が1件以上ある週に1回だけ起票する。dedupe は notify_issue
    （state＋marker検索）で、key は ISO 週。publish=False（既定）や
    App 鍵が無い環境では dry-run 計画のみで起票しない。
    """
    now = now or datetime.now(timezone.utc)
    facts = _load_facts(repo)
    tentative = [m for m in (e["meta"] for e in facts.values())
                 if m.get("tier", "tentative") == "tentative"]
    iso = now.isocalendar()
    key = f"tentative-review-{iso.year}-W{iso.week:02d}"
    if not tentative:
        return {"key": key, "action": "none", "tentative": 0}
    lines = [f"- {m.get('id')}: {m.get('claim')}" for m in
             sorted(tentative, key=lambda m: str(m.get("id")))]
    body = ("tentative fact の週次棚卸しです。本人確認が取れたものは "
            "memory/approvals/ に approval file を置いてください"
            "（不要なものは deprecate 提案）。\n\n" + "\n".join(lines))
    app = GitHubApp(agent, dry_run=not publish)
    result = notify_issue(
        app, state_dir or default_state_dir(), key,
        f"tentative-review {iso.year}-W{iso.week:02d}: "
        f"{len(tentative)}件", body)
    return {**result, "tentative": len(tentative)}


def decisions_review_issue(repo: Path, agent: str = "example-agent",
                           publish: bool = False,
                           state_dir: Path | None = None,
                           now: datetime | None = None) -> dict:
    """判断ログ週次集約 Issue（tentative 週次と同方式）。

    直近7日の decisions/*.md を situation 別に集約し、ルール化候補として
    週1回だけ起票する。dedupe は notify_issue、key は ISO 週。
    publish=False（既定）や App 鍵が無い環境では dry-run 計画のみ。
    """
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=7)).date().isoformat()
    entries = []
    d = repo / "decisions"
    if d.is_dir():
        for path in sorted(d.glob("*.md")):
            if path.name == "README.md":
                continue
            meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
            if meta and str(meta.get("date") or "") >= since:
                entries.append(meta)
    iso = now.isocalendar()
    key = f"decisions-review-{iso.year}-W{iso.week:02d}"
    if not entries:
        return {"key": key, "action": "none", "decisions": 0}
    by_situation: dict[str, list] = {}
    for m in entries:
        by_situation.setdefault(str(m.get("situation")), []).append(m)
    lines = []
    for situation in sorted(by_situation):
        lines.append(f"## {situation}")
        for m in by_situation[situation]:
            lines.append(f"- {m.get('agent')} {m.get('date')}: "
                         f"{m.get('choice')}（理由: {m.get('reason')}）")
    body = ("直近7日の判断ログ集約です。共通ルール化する候補があれば "
            "AGENTS.md / rules/ への昇格を承認してください"
            "（既定は本人の負担が一番少ない方向）。\n\n"
            + "\n".join(lines))
    app = GitHubApp(agent, dry_run=not publish)
    result = notify_issue(
        app, state_dir or default_state_dir(), key,
        f"decisions-review {iso.year}-W{iso.week:02d}: "
        f"{len(entries)}件", body)
    return {**result, "decisions": len(entries)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="curator（決定論）")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--publish", action="store_true",
                    help="daemon 経路で実 commit/publish する（既定は計画のみ）")
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    with repo_lock(default_state_dir() / "muse-brain-curator.lock") as locked:
        if locked is None:
            print("curator: locked, skip")
            return 0
        result = process_inbox(repo, dry_run=args.dry_run, limit=args.limit)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        if args.dry_run:
            issue = tentative_review_issue(repo, args.agent, publish=False)
            print(json.dumps({"tentative_issue": issue},
                             ensure_ascii=False, default=str))
            issue = decisions_review_issue(repo, args.agent, publish=False)
            print(json.dumps({"decisions_issue": issue},
                             ensure_ascii=False, default=str))
        if not args.dry_run:
            vres = validate_repo(repo, agent=args.agent)
            for e in vres.errors:
                print(f"ERROR {e}")
            if vres.errors:
                print("curator: validate failed, not committing")
                return 1
            pub = publish_after_curate(repo, args.agent,
                                       publish=args.publish)
            print(json.dumps({"publish": pub}, ensure_ascii=False,
                             default=str))
            issue = tentative_review_issue(repo, args.agent,
                                           publish=args.publish)
            print(json.dumps({"tentative_issue": issue},
                             ensure_ascii=False, default=str))
            issue = decisions_review_issue(repo, args.agent,
                                           publish=args.publish)
            print(json.dumps({"decisions_issue": issue},
                             ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
