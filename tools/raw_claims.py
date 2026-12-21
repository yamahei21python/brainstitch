"""raw-claims ローカル対応表（DESIGN §3.7、FR-3）。

~/.local/state/muse-raw-claims.jsonl。照合は正規化 raw との hash 一致（行番号非依存）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import default_state_dir, excerpt_sha256, now_utc_iso  # noqa: E402


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


class RawClaims:
    def __init__(self, state_dir: Path | None = None):
        self.path = (state_dir or default_state_dir()) / "muse-raw-claims.jsonl"

    def entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in
                self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def add(self, source_id: str, raw_file: str, snippet: str) -> dict:
        entry = {"source_id": source_id, "raw_file": raw_file,
                 "snippet_sha256": excerpt_sha256(snippet),
                 "snippet_len": len(snippet.encode("utf-8")),
                 "created_at": now_utc_iso()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def verify(self, source_id: str, raw_root: Path) -> bool:
        """raw ファイル内に snippet hash と一致する抜粋があるか。

        snippet 自体は保存しないため、raw 全文の正規化テキストから
        snippet_len バイト窓を走査して hash 一致を探す近似照合。
        """
        for entry in self.entries():
            if entry["source_id"] != source_id:
                continue
            raw_path = raw_root / entry["raw_file"]
            if not raw_path.is_file():
                return False
            text = normalize(raw_path.read_text(encoding="utf-8"))
            # 抜粋は文単位で現れる前提: 行・文の断片ごとに hash を照合
            fragments = re.split(r"(?<=[。\n])", text)
            candidates = fragments + [text[i:i + 200] for i in range(0, max(len(text) - 200, 1), 50)]
            return any(excerpt_sha256(c) == entry["snippet_sha256"]
                       for c in candidates if c.strip())
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="raw-claims 管理")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("source_id")
    a.add_argument("raw_file")
    a.add_argument("snippet")
    v = sub.add_parser("verify")
    v.add_argument("source_id")
    v.add_argument("--raw-root", default=str(Path.home()))
    sub.add_parser("list")
    args = ap.parse_args(argv)
    rc = RawClaims()
    if args.cmd == "add":
        print(rc.add(args.source_id, args.raw_file, args.snippet))
    elif args.cmd == "verify":
        ok = rc.verify(args.source_id, Path(args.raw_root))
        print("verified" if ok else "not verified")
        return 0 if ok else 1
    else:
        for e in rc.entries():
            print(json.dumps(e, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
