#!/usr/bin/env python3
"""Phase 0.5 計測: 固定パスの hash/size/mtime スナップショットと差分レポート。

実固定パスは読み取りのみ。書き込みは snapshots.jsonl への追記だけ。

使い方:
  snapshot.py [take] [--home DIR] [--out FILE]   # 1件取得して追記（既定）
  snapshot.py diff [--file FILE] [--from N] [--to M] [--json]
      # snapshots.jsonl の N 番目と M 番目（1始まり、負数は末尾から）を比較。
      # 既定は最後の2件。夜間job前後の比較用。
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

TARGETS = ["AGENTS.md", "SOUL.md", "IDENTITY.md", "TOOLS.md", "USER.md", "MEMORY.md",
           "memory/people/INDEX.md", "memory/groups/INDEX.md", "config/skills.yaml",
           "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md",
           "dreams/alignment/derived/ALIGNMENT_STATE.yaml.state",
           "dreams/alignment/repair/REPAIR_THREADS.yaml.threads",
           "memory/shopping/PROFILE.md", "memory/travel/PROFILE.md"]
DIRS = ["memory/topics", "memory/people", "memory/groups", "dreams/alignment/topics",
        "workspace/custom-skills", "workspace/custom-connectors"]
DEFAULT_FILE = Path(__file__).parent / "snapshots.jsonl"


def rec(p: Path) -> dict:
    try:
        st = p.lstat()
    except FileNotFoundError:
        return {"exists": False}
    if p.is_symlink():
        # symlink 先の内容変化も拾う（固定パス切替後の計測用）
        out = {"exists": True, "symlink": os.readlink(p), "mtime": st.st_mtime}
        if p.is_file():
            b = p.read_bytes()
            out["bytes"] = len(b)
            out["sha256"] = hashlib.sha256(b).hexdigest()
        return out
    if p.is_file():
        b = p.read_bytes()
        return {"exists": True, "bytes": len(b),
                "sha256": hashlib.sha256(b).hexdigest(), "mtime": st.st_mtime}
    return {"exists": True, "dir": True, "mtime": st.st_mtime}


def take(home: Path) -> dict:
    out = {"at": datetime.now(timezone.utc).isoformat(),
           "files": {t: rec(home / t) for t in TARGETS}, "dirs": {}}
    for d in DIRS:
        base = home / d
        entries = {}
        if base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.is_file() and not p.is_symlink():
                    entries[str(p.relative_to(base))] = {
                        "bytes": p.stat().st_size, "mtime": p.stat().st_mtime}
        out["dirs"][d] = entries
    return out


def _fmt_ts(epoch) -> str:
    if epoch is None:
        return "-"
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_change(a: dict, b: dict) -> dict | None:
    """固定パス1件の変化。変化なしは None。mtime のみの変化も拾う。"""
    if a == b:
        return None
    if not a.get("exists") and b.get("exists"):
        kind = "added"
    elif a.get("exists") and not b.get("exists"):
        kind = "removed"
    elif a.get("symlink") != b.get("symlink"):
        kind = "symlink-changed"
    elif a.get("sha256") != b.get("sha256"):
        kind = "content-changed"
    elif a.get("bytes") != b.get("bytes"):
        kind = "size-changed"
    else:
        kind = "mtime-only"
    return {"kind": kind,
            "bytes": [a.get("bytes"), b.get("bytes")],
            "sha256": [(a.get("sha256") or "")[:12] or None,
                       (b.get("sha256") or "")[:12] or None],
            "mtime": [_fmt_ts(a.get("mtime")), _fmt_ts(b.get("mtime"))],
            "symlink": [a.get("symlink"), b.get("symlink")]}


def diff_snapshots(a: dict, b: dict) -> dict:
    """2スナップショットの差分。夜間jobが何を書いたかの記録表素材。"""
    files = {}
    for name in sorted(set(a.get("files", {})) | set(b.get("files", {}))):
        change = _file_change(a.get("files", {}).get(name, {"exists": False}),
                              b.get("files", {}).get(name, {"exists": False}))
        if change:
            files[name] = change
    dirs = {}
    for d in sorted(set(a.get("dirs", {})) | set(b.get("dirs", {}))):
        ea, eb = a.get("dirs", {}).get(d, {}), b.get("dirs", {}).get(d, {})
        added = sorted(set(eb) - set(ea))
        removed = sorted(set(ea) - set(eb))
        changed = []
        for name in sorted(set(ea) & set(eb)):
            if ea[name] != eb[name]:
                changed.append({"path": name,
                                "bytes": [ea[name].get("bytes"), eb[name].get("bytes")],
                                "mtime": [_fmt_ts(ea[name].get("mtime")),
                                          _fmt_ts(eb[name].get("mtime"))]})
        if added or removed or changed:
            dirs[d] = {"added": added, "removed": removed, "changed": changed}
    return {"from_at": a.get("at"), "to_at": b.get("at"),
            "files": files, "dirs": dirs,
            "summary": {"files_changed": len(files),
                        "dirs_changed": len(dirs),
                        "dir_entries_changed": sum(
                            len(v["added"]) + len(v["removed"]) + len(v["changed"])
                            for v in dirs.values())}}


def render_diff(diff: dict) -> str:
    lines = [f"snapshot diff: {diff['from_at']} -> {diff['to_at']}"]
    s = diff["summary"]
    lines.append(f"固定パス変化 {s['files_changed']}件 / "
                 f"ディレクトリ変化 {s['dirs_changed']}件"
                 f"（エントリ {s['dir_entries_changed']}件）")
    if not diff["files"] and not diff["dirs"]:
        lines.append("変化なし")
    for name, c in diff["files"].items():
        lines.append(f"  {name}: {c['kind']} bytes {c['bytes'][0]}->{c['bytes'][1]} "
                     f"sha {c['sha256'][0]}->{c['sha256'][1]} "
                     f"mtime {c['mtime'][0]}->{c['mtime'][1]}")
        if c["symlink"][0] != c["symlink"][1]:
            lines.append(f"    symlink {c['symlink'][0]} -> {c['symlink'][1]}")
    for d, v in diff["dirs"].items():
        for name in v["added"]:
            lines.append(f"  {d}/{name}: added")
        for name in v["removed"]:
            lines.append(f"  {d}/{name}: removed")
        for c in v["changed"]:
            lines.append(f"  {d}/{c['path']}: changed bytes "
                         f"{c['bytes'][0]}->{c['bytes'][1]} "
                         f"mtime {c['mtime'][0]}->{c['mtime'][1]}")
    return "\n".join(lines)


def load_snapshots(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Phase 0.5 snapshot / diff")
    ap.add_argument("command", nargs="?", default="take", choices=["take", "diff"])
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--out", default=str(DEFAULT_FILE), help="take の追記先")
    ap.add_argument("--file", default=str(DEFAULT_FILE), help="diff の読み込み元")
    ap.add_argument("--from", dest="from_idx", type=int, default=-2,
                    help="比較元（1始まり、負数は末尾から。既定 -2）")
    ap.add_argument("--to", dest="to_idx", type=int, default=-1,
                    help="比較先（1始まり、負数は末尾から。既定 -1）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.command == "take":
        out = take(Path(args.home))
        dest = Path(args.out)
        with dest.open("a", encoding="utf-8") as f:
            f.write(json.dumps(out, ensure_ascii=False) + "\n")
        print(dest, out["at"],
              sum(1 for v in out["files"].values() if v["exists"]), "/", len(TARGETS))
        return 0

    snaps = load_snapshots(Path(args.file))
    if len(snaps) < 2:
        print(f"snapshot が {len(snaps)} 件しかありません（diff には2件必要）",
              file=sys.stderr)
        return 1
    try:
        a = snaps[args.from_idx - 1 if args.from_idx > 0 else args.from_idx]
        b = snaps[args.to_idx - 1 if args.to_idx > 0 else args.to_idx]
    except IndexError:
        print(f"index 範囲外: 全 {len(snaps)} 件", file=sys.stderr)
        return 1
    diff = diff_snapshots(a, b)
    print(json.dumps(diff, ensure_ascii=False, indent=1) if args.json
          else render_diff(diff))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
