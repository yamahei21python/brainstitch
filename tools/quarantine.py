"""quarantine（DESIGN §3.9、FR-8）。先送り禁止項目。

secret 検出パス: 本体を repo 外 600 退避 → プレースホルダ置換 → commit skip。
通知 dedupe キーは (path, sha256, state)。resolve 後再発は新規として再通知。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, default_state_dir, new_ulid, now_utc_iso, sha256_bytes  # noqa: E402


class Quarantine:
    def __init__(self, state_dir: Path | None = None):
        self.state_dir = state_dir or default_state_dir()
        self.state_path = self.state_dir / "muse-quarantine.json"
        self.blob_dir = self.state_dir / "muse-quarantine"

    def _load(self) -> dict:
        if self.state_path.is_file():
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        return {}

    def _save(self, state: dict) -> None:
        atomic_write(self.state_path,
                     json.dumps(state, ensure_ascii=False, indent=1).encode(), 0o600)

    def register(self, path: Path, reason: str) -> dict:
        """秘密を含むファイルを退避しプレースホルダ化する。通知要否を返す。"""
        data = path.read_bytes()
        digest = sha256_bytes(data)
        state = self._load()
        key = str(path.resolve())
        prev = state.get(key)
        notify = not (prev and prev.get("sha256") == digest
                      and prev.get("state") == "quarantined")
        qid = prev["id"] if prev and prev.get("state") == "quarantined" else new_ulid()
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.blob_dir, 0o700)
        atomic_write(self.blob_dir / qid, data, 0o600)
        atomic_write(path, f"[QUARANTINED:{qid}]\n".encode())
        state[key] = {"id": qid, "reason": reason, "sha256": digest,
                      "first_seen": (prev or {}).get("first_seen", now_utc_iso()),
                      "last_notified": now_utc_iso() if notify else (prev or {}).get("last_notified"),
                      "state": "quarantined"}
        self._save(state)
        return {"id": qid, "notify": notify, "sha256": digest}

    def resolve(self, path: Path) -> bool:
        state = self._load()
        key = str(path.resolve())
        if key not in state:
            return False
        state[key]["state"] = "resolved"
        state[key]["resolved_at"] = now_utc_iso()
        self._save(state)
        return True

    def is_quarantined(self, path: Path) -> bool:
        entry = self._load().get(str(path.resolve()))
        return bool(entry and entry.get("state") == "quarantined")

    def quarantined_paths(self) -> list[str]:
        return [p for p, e in self._load().items() if e.get("state") == "quarantined"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="quarantine 管理")
    ap.add_argument("command", choices=["list", "resolve", "register"])
    ap.add_argument("path", nargs="?")
    ap.add_argument("--reason", default="secret")
    args = ap.parse_args(argv)
    q = Quarantine()
    if args.command == "list":
        for p in q.quarantined_paths():
            print(p)
    elif args.command == "resolve":
        print("resolved" if q.resolve(Path(args.path)) else "not quarantined")
    else:
        print(q.register(Path(args.path), args.reason))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
