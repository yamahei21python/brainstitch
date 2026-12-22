"""curate_index.py: index / PEOPLE_INDEX の再生成（curate.py から分割）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, dump_frontmatter, now_utc_iso, parse_frontmatter  # noqa: E402
from curate_store import VERSION  # noqa: E402

__all__ = ["_regenerate_index", "_regenerate_people_index"]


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
