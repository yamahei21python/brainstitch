"""validate（DESIGN §5.7）。local full / --repo-only。

secret・schema・ownership・path 違反は failure。hot 予算超過は警告（block しない）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    LEGACY_ID_RE, SHA256_RE, is_slug, is_ulid, is_utc_ts, load_yaml,
    estimate_tokens, ownership_errors, parse_frontmatter, parse_utc,
)
from hooks_config import check_hooks  # noqa: E402
from scan_secrets import scan_repo  # noqa: E402
from check_skill_duplicates import managed_report  # noqa: E402

SOURCE_KINDS = {"statement", "email", "measurement", "document", "user_confirmation"}
PII_CLASSES = {"none", "personal", "health", "finance", "relationship", "location"}
APPROVAL_KINDS = {"user_confirmation", "pii_approval", "deprecate_approval"}
INBOX_KINDS = {"fact_proposal", "evidence_add", "promotion_request",
               "deprecate_request", "entity_proposal", "topic_proposal"}


class Result:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.info: list[str] = []

    def err(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)


def load_approvals(repo: Path, res: Result) -> dict:
    """memory/approvals/<ULID>.yaml を検証して {id: data} を返す。"""
    approvals = {}
    d = repo / "memory" / "approvals"
    if not d.is_dir():
        return approvals
    for path in sorted(d.glob("*.yaml")):
        rel = path.relative_to(repo).as_posix()
        try:
            data = load_yaml(path)
        except Exception as e:
            res.err(f"{rel}: YAML parse error: {e}")
            continue
        if not isinstance(data, dict):
            res.err(f"{rel}: approval must be a mapping")
            continue
        aid = data.get("id")
        if not is_ulid(aid) or path.stem != aid:
            res.err(f"{rel}: id must be ULID and match filename")
            continue
        if data.get("kind") not in APPROVAL_KINDS:
            res.err(f"{rel}: kind must be one of {sorted(APPROVAL_KINDS)}")
        if data.get("approved_by") != "human":
            res.err(f"{rel}: approved_by must be 'human' (承認偽装拒否)")
        if not is_utc_ts(data.get("at")):
            res.err(f"{rel}: at must be UTC timestamp with Z")
        refs = data.get("subject_refs")
        if not isinstance(refs, list) or not (1 <= len(refs) <= 100):
            res.err(f"{rel}: subject_refs must be a list of 1..100")
        elif len(set(map(str, refs))) != len(refs):
            res.err(f"{rel}: subject_refs must not contain duplicates")
        note = data.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 500):
            res.err(f"{rel}: note must be <=500 chars")
        approvals[aid] = data
    return approvals


def check_approval_ref(res, rel, ref, kind, subject_ids, approvals):
    """approval_ref の実在・kind・subject_refs 包含を検査する。"""
    if not is_ulid(ref):
        res.err(f"{rel}: approval_ref must be ULID")
        return False
    data = approvals.get(ref)
    if data is None:
        res.err(f"{rel}: approval_ref {ref} not found (承認ファイル不在)")
        return False
    if data.get("kind") != kind:
        res.err(f"{rel}: approval kind must be {kind}, got {data.get('kind')}")
        return False
    refs = [str(r) for r in data.get("subject_refs") or []]
    if not any(str(s) in refs for s in subject_ids):
        res.err(f"{rel}: subject {subject_ids} not in approval subject_refs")
        return False
    return True


def _check_evidence(res, rel, ev, legacy_ids, seen_source_ids):
    if not isinstance(ev, dict):
        res.err(f"{rel}: evidence must be a mapping")
        return
    sid = ev.get("source_id")
    if is_ulid(sid):
        pass
    elif isinstance(sid, str) and LEGACY_ID_RE.match(sid):
        if sid not in legacy_ids:
            res.err(f"{rel}: legacy source_id {sid} not in allowlist")
    else:
        res.err(f"{rel}: source_id must be ULID (legacy 32hex は allowlist のみ)")
    if isinstance(sid, str):
        if sid in seen_source_ids:
            res.err(f"{rel}: duplicate source_id {sid} (evidence 横断一意性違反)")
        seen_source_ids.add(sid)
    if ev.get("source_kind") not in SOURCE_KINDS:
        res.err(f"{rel}: source_kind invalid: {ev.get('source_kind')!r}")
    for field in ("origin_key", "recorded_by", "verified_by"):
        if not isinstance(ev.get(field), str) or not ev[field]:
            res.err(f"{rel}: evidence.{field} required")
    if isinstance(ev.get("origin_key"), str) and len(ev["origin_key"]) > 256:
        res.err(f"{rel}: origin_key >256 chars")
    if not isinstance(ev.get("hash_verified"), bool):
        res.err(f"{rel}: hash_verified must be bool")
    if parse_utc(ev.get("date")) is None:
        res.err(f"{rel}: evidence.date must be UTC date/timestamp")
    excerpt = ev.get("excerpt")
    if not isinstance(excerpt, str) or len(excerpt) > 200:
        res.err(f"{rel}: excerpt must be string <=200 chars")
    sha = ev.get("excerpt_sha256")
    if not isinstance(sha, str) or not SHA256_RE.match(sha):
        res.err(f"{rel}: excerpt_sha256 must be 64 hex")


def promotion_ok(fact: dict, approvals: dict) -> tuple[bool, str]:
    """昇格条件（DESIGN §3.2）。curate.py と共有する。"""
    evidence = fact.get("evidence") or []
    if any(ev.get("hash_verified") is not True for ev in evidence):
        return False, "hash_verified false の evidence がある"
    # (a) user_confirmation + 人間承認ファイル
    for ev in evidence:
        if ev.get("source_kind") == "user_confirmation":
            ref = fact.get("approval_ref") or ev.get("approval_ref")
            data = approvals.get(ref) if isinstance(ref, str) else None
            if data and data.get("kind") == "user_confirmation" and \
                    data.get("approved_by") == "human" and \
                    str(fact.get("id")) in [str(r) for r in data.get("subject_refs") or []]:
                return True, "user_confirmation + approval file"
            return False, "user_confirmation には人間承認ファイル必須"
    # (b) 2 origins / 2 kinds / 2 agents
    origins = {ev.get("origin_key") for ev in evidence}
    kinds = {ev.get("source_kind") for ev in evidence}
    agents = {ev.get("recorded_by") for ev in evidence}
    if len(evidence) >= 2 and len(origins) == len(evidence) and \
            len(kinds) >= 2 and len(agents) >= 2:
        return True, "2 origins / 2 kinds / 2 agents"
    return False, "昇格条件不成立（origin/kind/agent 独立性不足）"


def validate_facts(repo, res, approvals, legacy_ids, volatile_tags):
    seen_source_ids: set = set()
    facts = {}
    base = repo / "memory" / "facts"
    if not base.is_dir():
        return facts
    for path in sorted(base.rglob("*.md")):
        rel = path.relative_to(repo).as_posix()
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        if meta is None:
            res.err(f"{rel}: frontmatter missing/invalid")
            continue
        fid = meta.get("id")
        if not is_ulid(fid) or path.stem != fid:
            res.err(f"{rel}: id must be ULID and match filename")
            continue
        facts[fid] = meta
        claim = meta.get("claim")
        if not isinstance(claim, str) or not claim or len(claim) > 300:
            res.err(f"{rel}: claim required <=300 chars")
        if len(body) > 4000:
            res.err(f"{rel}: body >4000 chars")
        if meta.get("kind") not in ("fact", "preference", "policy", "event"):
            res.err(f"{rel}: kind invalid")
        if meta.get("tier") not in ("tentative", "confirmed", "deprecated"):
            res.err(f"{rel}: tier invalid")
        if meta.get("sensitivity") != "public_to_agents":
            res.err(f"{rel}: sensitivity must be public_to_agents (restricted 拒否)")
        pii = meta.get("pii_class")
        if pii not in PII_CLASSES:
            res.err(f"{rel}: pii_class invalid")
        elif pii != "none":
            check_approval_ref(res, rel, meta.get("approval_ref"),
                               "pii_approval", [fid], approvals)
        tags = meta.get("tags") or []
        if not isinstance(tags, list) or len(tags) > 16:
            res.err(f"{rel}: tags must be list <=16")
            tags = []
        # invalid_at: 世界で真でなくなった時刻（valid_until=揮発期限とは別軸、bi-temporal）
        invalid_at = meta.get("invalid_at")
        if meta.get("tier") == "deprecated":
            if not is_utc_ts(invalid_at):
                res.err(f"{rel}: deprecated fact requires invalid_at (UTC)")
        elif invalid_at is not None:
            res.err(f"{rel}: invalid_at must be null unless tier=deprecated")
        volatile = meta.get("kind") == "event" or bool(set(tags) & set(volatile_tags))
        if volatile and parse_utc(meta.get("valid_until")) is None:
            res.err(f"{rel}: volatile fact requires valid_until (UTC)")
        for field in ("created_at", "updated_at"):
            if not is_utc_ts(meta.get(field)):
                res.err(f"{rel}: {field} must be UTC timestamp with Z")
        evidence = meta.get("evidence")
        if not isinstance(evidence, list) or not evidence or len(evidence) > 8:
            res.err(f"{rel}: evidence required, 1..8 items")
            evidence = evidence if isinstance(evidence, list) else []
        if meta.get("evidence_count") != len(evidence):
            res.err(f"{rel}: evidence_count must equal len(evidence)")
        for ev in evidence:
            _check_evidence(res, rel, ev, legacy_ids, seen_source_ids)
        if meta.get("tier") == "confirmed":
            ok, why = promotion_ok(meta, approvals)
            if not ok:
                res.err(f"{rel}: confirmed but promotion condition unmet: {why}")
    return facts


def validate_entities(repo, res, facts):
    base = repo / "memory" / "entities"
    if not base.is_dir():
        return
    for sub in ("people", "groups"):
        d = base / sub
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.md")):
            rel = path.relative_to(repo).as_posix()
            if not is_slug(path.stem):
                res.err(f"{rel}: slug invalid")
                continue
            meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
            if meta is None:
                res.err(f"{rel}: frontmatter missing/invalid")
                continue
            if not is_ulid(meta.get("id")):
                res.err(f"{rel}: entity id must be ULID")
            if meta.get("type") not in ("person", "group"):
                res.err(f"{rel}: type invalid")
            for field, cap in (("name", 120), ("display_name", 120),
                               ("role", 120), ("summary", 500)):
                v = meta.get(field)
                if v is not None and (not isinstance(v, str) or len(v) > cap):
                    res.err(f"{rel}: {field} must be string <={cap} chars")
            aliases = meta.get("aliases") or []
            if not isinstance(aliases, list) or len(aliases) > 20 or \
                    any(not isinstance(a, str) or len(a) > 64 for a in aliases):
                res.err(f"{rel}: aliases must be list <=20, each <=64 chars")
            if not isinstance(meta.get("priority"), int):
                res.err(f"{rel}: priority must be int")
            if not isinstance(meta.get("revision"), int) or meta["revision"] < 1:
                res.err(f"{rel}: revision must be int >=1")
            if not is_utc_ts(meta.get("updated_at")):
                res.err(f"{rel}: updated_at must be UTC timestamp with Z")
            desc = meta.get("description")
            if not isinstance(desc, str) or not desc or len(desc) > 300:
                res.err(f"{rel}: description required <=300 chars (いつ読むか)")
            if len(body) > 4000:
                res.err(f"{rel}: body >4000 chars")
            for fid in meta.get("facts") or []:
                fact = facts.get(fid)
                if fact is None:
                    res.err(f"{rel}: facts[] references unknown fact {fid}")
                elif fact.get("tier") != "confirmed":
                    res.err(f"{rel}: facts[] must contain confirmed only ({fid})")


def validate_rules(repo, res):
    """rules/*.md は cold単位。description frontmatter（いつ読むか）必須。"""
    d = repo / "rules"
    if not d.is_dir():
        return
    for path in sorted(d.glob("*.md")):
        rel = path.relative_to(repo).as_posix()
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        desc = (meta or {}).get("description")
        if not isinstance(desc, str) or not desc or len(desc) > 300:
            res.err(f"{rel}: description frontmatter required <=300 chars (いつ読むか)")


def validate_decisions(repo, res):
    """decisions/*.md（README除く）は判断ログ。frontmatter必須。"""
    d = repo / "decisions"
    if not d.is_dir():
        return
    for path in sorted(d.glob("*.md")):
        if path.name == "README.md":
            continue
        rel = path.relative_to(repo).as_posix()
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        meta = meta or {}
        for field, cap in (("description", 300), ("agent", 64),
                           ("situation", 300), ("choice", 300),
                           ("reason", 500)):
            v = meta.get(field)
            if not isinstance(v, str) or not v or len(v) > cap:
                res.err(f"{rel}: {field} required <={cap} chars")
        date = str(meta.get("date") or "")
        if len(date) != 10 or date[4] != "-" or date[7] != "-":
            res.err(f"{rel}: date must be YYYY-MM-DD")


def validate_inbox(repo, res):
    agents = repo / "agents"
    if not agents.is_dir():
        return
    for path in sorted(agents.glob("*/inbox/*.json")):
        rel = path.relative_to(repo).as_posix()
        if path.stat().st_size > 64 * 1024:
            res.err(f"{rel}: inbox file >64KB")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            res.err(f"{rel}: JSON parse error: {e}")
            continue
        if not (is_ulid(data.get("id")) or
                (isinstance(data.get("id"), str) and LEGACY_ID_RE.match(data["id"]))):
            res.err(f"{rel}: inbox id must be ULID or legacy 32hex")
        if data.get("kind") not in INBOX_KINDS:
            res.err(f"{rel}: inbox kind invalid: {data.get('kind')!r}")
        if not is_utc_ts(data.get("created_at")):
            res.err(f"{rel}: created_at must be UTC timestamp with Z")
        payload = data.get("payload")
        if not isinstance(payload, dict):
            res.err(f"{rel}: payload must be a mapping")
            continue
        if payload.get("sensitivity") == "restricted":
            res.err(f"{rel}: sensitivity restricted is not allowed in repo")
        slug = payload.get("slug") or payload.get("topic_slug")
        if slug is not None and not is_slug(slug):
            res.err(f"{rel}: slug invalid (path traversal 拒否): {slug!r}")


def license_errors(repo: Path) -> list[str]:
    """全 skill と tools-dist コンポーネントにライセンス欄があるか（#64）。

    - `skills/<name>/skill.yaml` に非空の `license` 必須
    - `license` が Apache-2.0 でない skill（第三者物）は非空の
      `origin` 必須で、ルート `NOTICE.md` に `skills/<name>/` の
      記載必須（NOTICE.md 自体が無い場合も error）
    - `tools-dist/` 直下の各ディレクトリは `tools-dist/COMPONENTS.yaml` に
      `path` と非空 `license` を記載必須（未記載・余剰 path も error）
    """
    errors: list[str] = []
    repo = Path(repo)
    notice = repo / "NOTICE.md"
    notice_text = notice.read_text(encoding="utf-8", errors="ignore") \
        if notice.is_file() else None
    skills = repo / "skills"
    if skills.is_dir():
        for d in sorted(p for p in skills.iterdir()
                        if p.is_dir() and not p.name.startswith(".")):
            sy = d / "skill.yaml"
            if not sy.is_file():
                errors.append(
                    f"skills/{d.name}: skill.yaml が無い（license 欄必須）")
                continue
            try:
                data = load_yaml(sy) or {}
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    f"skills/{d.name}/skill.yaml: parse error: {exc}")
                continue
            license_name = str(data.get("license") or "").strip()
            if not license_name:
                errors.append(
                    f"skills/{d.name}/skill.yaml: license 欄が無い")
            elif license_name.lower() != "apache-2.0":
                # 第三者物: 出所（origin）と NOTICE.md 記載を必須にする。
                if not str(data.get("origin") or "").strip():
                    errors.append(
                        f"skills/{d.name}/skill.yaml: license が "
                        "Apache-2.0 でないため origin 欄が必須")
                if notice_text is None:
                    errors.append(
                        f"skills/{d.name}: 第三者物のため NOTICE.md に "
                        f"skills/{d.name}/ の記載が必須だが "
                        "NOTICE.md が無い")
                elif f"skills/{d.name}/" not in notice_text:
                    errors.append(
                        f"NOTICE.md: skills/{d.name}/ の記載が無い"
                        "（第三者物）")
    td = repo / "tools-dist"
    if td.is_dir():
        names = sorted(p.name for p in td.iterdir()
                       if p.is_dir() and not p.name.startswith("."))
        manifest = td / "COMPONENTS.yaml"
        if names and not manifest.is_file():
            errors.append(
                "tools-dist/COMPONENTS.yaml が無い（ライセンス台帳）")
        elif manifest.is_file():
            try:
                comps = (load_yaml(manifest) or {}).get("components") or []
            except Exception as exc:  # noqa: BLE001
                errors.append(f"tools-dist/COMPONENTS.yaml: parse error: {exc}")
                comps = []
            seen = {}
            for c in comps:
                if not isinstance(c, dict) or not str(c.get("path") or "").strip():
                    errors.append(
                        "tools-dist/COMPONENTS.yaml: path 必須の行がある")
                    continue
                path = str(c["path"])
                if not str(c.get("license") or "").strip():
                    errors.append(
                        f"tools-dist/COMPONENTS.yaml: {path} の license 欄が無い")
                seen[path] = c
            for n in names:
                if n not in seen:
                    errors.append(
                        f"tools-dist/{n}: COMPONENTS.yaml に記載が無い")
            for p in sorted(seen):
                if p not in names:
                    errors.append(
                        f"tools-dist/COMPONENTS.yaml: {p} が実在しない")
    return errors


def validate_legacy_user_copies(repo: Path, res: Result) -> None:
    """agents/<agent>/USER.md は旧コピー。root USER.md が正本。

    root USER.md が存在する instance では、agent 側コピーが正本と一致しない
    限り error（どちらが正本か迷う状態を機械的に排除する）。
    """
    root = repo / "USER.md"
    if not root.is_file():
        return
    canonical = root.read_bytes()
    agents = repo / "agents"
    if not agents.is_dir():
        return
    for path in sorted(agents.glob("*/USER.md")):
        if path.is_file() and path.read_bytes() != canonical:
            rel = path.relative_to(repo).as_posix()
            # 移行期は warning（既存 repo の publish を一斉に止めない）。
            res.warn(
                f"{rel}: legacy USER.md copy differs from root USER.md "
                "(root USER.md is canonical; sync or remove the copy)")


def validate_repo(repo: Path, repo_only: bool = False, agent: str = "example-agent") -> Result:
    res = Result()
    repo = Path(repo)
    for e in ownership_errors(repo, agent):
        res.err(e)
    validate_legacy_user_copies(repo, res)
    brain = {}
    if (repo / "config" / "brain.yaml").is_file():
        brain = load_yaml(repo / "config" / "brain.yaml") or {}
    if brain.get("phase", 0) >= 2:
        own = load_yaml(repo / "ownership.yaml") or {}
        for name, spec in (own.get("writers") or {}).items():
            if (spec or {}).get("designated") == "TBD":
                res.err(f"ownership: {name} designated TBD (Phase 2 以降は error)")
    legacy_ids = set()
    legacy_path = repo / "index" / "legacy-source-ids.json"
    if legacy_path.is_file():
        try:
            legacy_ids = set(json.loads(legacy_path.read_text(encoding="utf-8")).get("ids") or [])
        except Exception as e:
            res.err(f"index/legacy-source-ids.json: parse error: {e}")
    approvals = load_approvals(repo, res)
    facts = validate_facts(repo, res, approvals, legacy_ids,
                           brain.get("volatile_tags") or [])
    validate_entities(repo, res, facts)
    validate_rules(repo, res)
    validate_decisions(repo, res)
    validate_inbox(repo, res)
    # hook定義の単一正本（config/hooks.yaml）と生成物の乖離検知
    for e in check_hooks(repo):
        res.err(e)
    for e in license_errors(repo):
        res.err(e)
    # managed_skills strict（#53）: 認可正本 config/brain.yaml がある
    # instance でだけ、skill.yaml の managed=true（retired 除く）との
    # 不一致を error にする。公開repo（brain.yaml 無し）は対象外。
    if (repo / "config" / "brain.yaml").is_file():
        managed = managed_report(repo)
        if managed["only_in_skill_yaml"]:
            res.err("managed_skills 未登録（skill.yaml managed=true）: "
                    + ", ".join(managed["only_in_skill_yaml"]))
        if managed["only_in_brain"]:
            res.err("managed_skills 余分（skill.yaml managed=true でない/"
                    "retired）: " + ", ".join(managed["only_in_brain"]))
    for e in scan_repo(repo):
        res.err(e)
    # hot 予算: build があれば実測、超過は警告のみ（block しない）
    build = repo / "build"
    if build.is_dir():
        files = [p for p in build.glob("*.md") if p.is_file()]
        total = sum(p.stat().st_size for p in files)
        tokens = sum(estimate_tokens(p.read_text(encoding="utf-8", errors="ignore"))
                     for p in files)
        cap = (brain.get("hot_budget_kb") or {}).get("cap_total", 256.0)
        cap_tokens = (brain.get("hot_budget_kb") or {}).get("cap_tokens_estimate", 80000)
        res.info.append(f"hot build: {total}B / ~{tokens} tokens (cap {cap}KB / ~{cap_tokens} tokens)")
        if total > cap * 1024 or tokens > cap_tokens:
            res.warn(f"hot budget exceeded: build {total}B/~{tokens}tok > cap {cap}KB/~{cap_tokens}tok (Issue 化対象)")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="muse-brain validate")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--repo-only", action="store_true",
                    help="GHA 用: repo 内容のみ（raw-claims 等のローカル state 前提なし）")
    ap.add_argument("--agent", default="example-agent")
    args = ap.parse_args(argv)
    res = validate_repo(Path(args.repo), repo_only=args.repo_only, agent=args.agent)
    for i in res.info:
        print(f"INFO {i}")
    for w in res.warnings:
        print(f"WARN {w}")
    for e in res.errors:
        print(f"ERROR {e}")
    mode = "repo-only" if args.repo_only else "local"
    print(f"validate[{mode}]: {len(res.errors)} error(s), {len(res.warnings)} warning(s)")
    return 1 if res.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
