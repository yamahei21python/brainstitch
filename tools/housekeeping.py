"""バックアップ TTL・サイズ上限・自動削除（DESIGN §3.7、FR-7）。先送り禁止項目。"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import load_yaml  # noqa: E402

KINDS = ("heal", "rejected", "ingest")


def cleanup(backup_root: Path, ttl_days: int = 14, max_mb: int = 512,
            now: float | None = None, dry_run: bool = False) -> dict:
    now = time.time() if now is None else now
    removed, freed = [], 0
    entries = []
    for kind in KINDS:
        d = backup_root / kind
        if not d.is_dir():
            continue
        for entry in sorted(d.iterdir()):
            if entry.is_dir():
                size = sum(p.stat().st_size for p in entry.rglob("*") if p.is_file())
                entries.append((entry.stat().st_mtime, entry, size))
    entries.sort()  # 古い順
    total = sum(s for _, _, s in entries)
    for mtime, entry, size in entries:
        expired = now - mtime > ttl_days * 86400
        over_size = total > max_mb * 1024 * 1024
        if expired or over_size:
            removed.append(str(entry))
            freed += size
            total -= size
            if not dry_run:
                shutil.rmtree(entry, ignore_errors=True)
    return {"removed": removed, "freed_bytes": freed, "remaining_bytes": total}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="backup housekeeping")
    ap.add_argument("--backup-root", default=str(Path.home() / "backups"))
    ap.add_argument("--repo", default=".")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    brain = {}
    cfg = Path(args.repo) / "config" / "brain.yaml"
    if cfg.is_file():
        brain = load_yaml(cfg) or {}
    result = cleanup(Path(args.backup_root),
                     ttl_days=brain.get("backup_ttl_days", 14),
                     max_mb=brain.get("backup_max_mb", 512),
                     dry_run=args.dry_run)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
