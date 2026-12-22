#!/usr/bin/env python3
"""link.py: render / link / heal / verify / bootstrap の CLI エントリ。

実装は link_render.py（対応表・render・INDEX 圧縮）と
link_sync.py（symlink・content-sync・heal・bootstrap・verify）に分割。
固定パスは --home で差し替え可能（テスト・dry-run 用）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write  # noqa: E402
from link_render import *  # noqa: F401,F403
from link_render import _read, compress_index  # noqa: E402
from link_sync import *  # noqa: F401,F403

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="link/render/heal/bootstrap/verify")
    ap.add_argument("command", choices=["render", "link", "heal", "verify", "bootstrap",
                                        "compress-index", "content-sync"])
    ap.add_argument("--kind", choices=["people", "groups"], default="people",
                    help="compress-index 対象")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--choose", choices=["repo", "local"])
    ap.add_argument("--only", action="append", default=[],
                    help="heal/content-sync 対象パス（複数可、末尾一致）")
    ap.add_argument("--enable", action="append", default=[],
                    help="content-sync 有効化（キー名/パス末尾/all、複数可）。"
                         "未切替パスはこれが無いと書込まない")
    args = ap.parse_args(argv)
    repo, home = Path(args.repo).resolve(), Path(args.home).expanduser().resolve()
    if args.command == "compress-index":
        # INDEX.full.md → INDEX.hot.md を生成（full 更新時に再実行する）
        src = repo / "agents" / args.agent / "memory" / args.kind / "INDEX.full.md"
        dst = src.with_name("INDEX.hot.md")
        text = compress_index(_read(src), args.kind)
        if not text:
            print(json.dumps({"error": f"no entries in {src}"}, ensure_ascii=False))
            return 1
        if not args.dry_run:
            atomic_write(dst, text.encode())
        print(json.dumps({"written": str(dst), "bytes": len(text.encode()),
                          "entries": text.count("\n- ")}, ensure_ascii=False))
    elif args.command == "render":
        print(json.dumps(render(repo, args.agent), ensure_ascii=False))
    elif args.command == "link":
        print(json.dumps(link(repo, home, args.agent, args.dry_run),
                         ensure_ascii=False, indent=1))
    elif args.command == "heal":
        print(json.dumps(heal(repo, home, args.agent, dry_run=args.dry_run,
                              only=args.only or None, enable=args.enable),
                         ensure_ascii=False, indent=1))
    elif args.command == "content-sync":
        print(json.dumps(content_sync(repo, home, args.agent,
                                      dry_run=args.dry_run,
                                      only=args.only or None,
                                      enable=args.enable),
                         ensure_ascii=False, indent=1))
    elif args.command == "verify":
        rows = verify(repo, home, args.agent)
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0 if all(r["ok"] for r in rows) else 1
    else:
        print(json.dumps(bootstrap(repo, home, args.agent, args.choose),
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
