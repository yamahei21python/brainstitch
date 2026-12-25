#!/usr/bin/env python3
"""tools-registry を読んで各ツールの導入状態を判定する（決定論・install しない）。

判定: absent（presence無し）/ present / version-ok / version-mismatch /
      version-fail / health-ok / health-fail / skipped（未採用など verify対象外）。
install は一切実行しない。health_cmd は --health 指定時のみ実行する
（ネットワーク・サービスに触るため既定では走らせない）。

ピン方針（既定は報告のみ、--strict-pins で exit 1）:
- scope: common の adopted で version: unpinned は `unpinned_reason` 必須
- scope: undecided は `review_by`（YYYY-MM-DD）必須、期限切れ（--today 基準）は issue

status 成果物（複数 agent の突合）:
- --json: 判定結果を JSON で出す（時刻なし・決定論）
- --agent X --write-status PATH: generated_at・agent 付きの status JSON を
  原子的に書く（共通 status 成果物の入力。秘密は含まない）
- --compare FILE...: 複数 agent の status JSON を突合し、版不一致を検出
  （不一致があれば exit 1）
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write  # noqa: E402


def load_registry(repo: Path) -> list[dict]:
    path = repo / "tools-registry" / "registry.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data.get("tools", [])


def _run(cmd: str, timeout: int = 15) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def check_tool(tool: dict, health: bool = False) -> dict:
    name = tool["name"]
    row = {
        "name": name,
        "scope": tool.get("scope"),
        "status": tool.get("status"),
        "pin": tool.get("version"),
        "state": "skipped",
        "version": None,
        "detail": tool.get("status", ""),
    }
    if tool.get("status") == "not-adopted" or not tool.get("verify_cmd"):
        return row
    presence = tool.get("presence") or []
    missing = [p for p in presence
               if not Path(p).expanduser().exists()]
    if missing:
        row["state"] = "absent"
        row["detail"] = "missing: " + ", ".join(missing)
        return row
    row["state"], row["detail"] = "present", ""
    pin = str(tool.get("version", "unpinned"))
    if tool.get("version_cmd"):
        code, out = _run(tool["version_cmd"])
        actual = out.splitlines()[-1].strip() if out else ""
        row["version"] = actual or None
        if code != 0:
            row["state"], row["detail"] = "version-fail", actual
        elif pin != "unpinned" and pin not in actual:
            row["state"], row["detail"] = (
                "version-mismatch", f"pin={pin} actual={actual}")
        else:
            row["state"], row["detail"] = "version-ok", actual
    if health and tool.get("health_cmd"):
        code, out = _run(tool["health_cmd"])
        if code == 0:
            row["state"] = "health-ok"
        else:
            row["state"] = "health-fail"
            row["detail"] = out.splitlines()[-1] if out else ""
    return row


def _parse_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def pin_issues(tools: list[dict], today: date | None = None) -> list[dict]:
    """pin 方針の未達を列挙する（promote はしない。報告のみ）。

    - scope: common の adopted で version: unpinned は unpinned_reason 必須
    - scope: undecided は review_by（YYYY-MM-DD）必須、期限切れは issue
    """
    today = today or date.today()
    issues: list[dict] = []
    for t in tools:
        name = t.get("name")
        scope = t.get("scope")
        pin = str(t.get("version", "unpinned"))
        if (scope == "common" and t.get("status") == "adopted"
                and pin == "unpinned"
                and not str(t.get("unpinned_reason") or "").strip()):
            issues.append({
                "name": name, "kind": "unpinned-reason-missing",
                "detail": "scope=common adopted の unpinned は "
                          "unpinned_reason を書く"})
        if scope == "undecided":
            raw = t.get("review_by")
            parsed = _parse_date(raw) if raw is not None else None
            if raw is None or not str(raw).strip():
                issues.append({
                    "name": name, "kind": "undecided-deadline-missing",
                    "detail": "scope=undecided は review_by (YYYY-MM-DD) 必須"})
            elif parsed is None:
                issues.append({
                    "name": name, "kind": "undecided-deadline-invalid",
                    "detail": f"review_by が日付でない: {raw}"})
            elif parsed < today:
                issues.append({
                    "name": name, "kind": "undecided-expired",
                    "detail": f"review_by {raw} < {today.isoformat()}（判断）"})
    return issues


def _load_status(path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("tools"), list):
        raise ValueError("status JSON の形式が違う（tools 配列が必要）")
    return data


def compare_statuses(docs: list[dict]) -> dict:
    """複数 agent の status を突合する（agent × tool の状態・版の並び）。"""
    agents: list[str] = []
    by_agent: dict[str, dict[str, dict]] = {}
    for idx, doc in enumerate(docs):
        base = str(doc.get("agent") or f"agent{idx + 1}")
        name, n = base, 2
        while name in by_agent:
            name = f"{base}#{n}"
            n += 1
        agents.append(name)
        by_agent[name] = {
            r["name"]: r for r in doc.get("tools", [])
            if isinstance(r, dict) and r.get("name")}
    all_names = sorted({n for rows in by_agent.values() for n in rows})
    rows, mismatches = [], []
    for name in all_names:
        states = {a: (by_agent[a].get(name) or {}).get("state")
                  for a in agents}
        versions = {a: (by_agent[a].get(name) or {}).get("version")
                    for a in agents}
        known = {v for v in versions.values() if v not in (None, "")}
        mismatch = (len(known) > 1
                    or any(s == "version-mismatch" for s in states.values()))
        row = {"name": name, "states": states, "versions": versions,
               "mismatch": mismatch}
        rows.append(row)
        if mismatch:
            mismatches.append({"name": name, "versions": versions,
                               "states": states})
    return {"schema": 1, "agents": agents, "tools": rows,
            "mismatches": mismatches}


def _compare_main(paths: list[str]) -> int:
    docs = []
    for p in paths:
        try:
            docs.append(_load_status(p))
        except (OSError, ValueError) as exc:
            print(json.dumps({"error": f"{p}: {exc}"}, ensure_ascii=False),
                  file=sys.stderr)
            return 2
    result = compare_statuses(docs)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["mismatches"] else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="verify tools-registry state")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--health", action="store_true",
                    help="health_cmd も実行する（サービスに触る）")
    ap.add_argument("--json", action="store_true",
                    help="判定結果を JSON で出力（時刻なし・決定論）")
    ap.add_argument("--agent", default=None,
                    help="status 成果物に記録する agent 名")
    ap.add_argument("--write-status", default=None, metavar="PATH",
                    help="generated_at・agent 付きの status JSON を書く")
    ap.add_argument("--compare", nargs="+", metavar="PATH",
                    help="複数 agent の status JSON を突合し版不一致を検出")
    ap.add_argument("--strict-pins", action="store_true",
                    help="pin 方針の未達があれば exit 1")
    ap.add_argument("--today", default=None,
                    help="review_by 期限判定の基準日（YYYY-MM-DD、既定: 今日）")
    args = ap.parse_args(argv)
    if args.compare:
        return _compare_main(args.compare)
    if args.today and _parse_date(args.today) is None:
        ap.error("--today は YYYY-MM-DD")
    repo = Path(args.repo).resolve()
    tools = load_registry(repo)
    rows = [check_tool(t, health=args.health) for t in tools]
    today = _parse_date(args.today) if args.today else date.today()
    issues = pin_issues(tools, today)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    doc = {"schema": 1, "agent": args.agent, "tools": rows,
           "counts": counts, "pin_issues": issues}
    if args.write_status:
        out_doc = {
            **doc,
            "generated_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
        }
        atomic_write(Path(args.write_status),
                     (json.dumps(out_doc, ensure_ascii=False, indent=1)
                      + "\n").encode("utf-8"), 0o600)
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        width = max((len(r["name"]) for r in rows), default=1)
        for r in rows:
            print(f"{r['name']:<{width}}  {r['state']:<16}  {r['detail']}")
        for i in issues:
            print(f"PIN {i['name']}: {i['kind']} ({i['detail']})")
    bad = [r for r in rows if r["state"].endswith(("fail", "mismatch"))]
    if bad:
        return 1
    if args.strict_pins and issues:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
