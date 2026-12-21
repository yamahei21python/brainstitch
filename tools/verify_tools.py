#!/usr/bin/env python3
"""tools-registry を読んで各ツールの導入状態を判定する（決定論・副作用なし）。

判定: absent（presence無し）/ present / version-ok / version-mismatch /
      health-ok / health-fail / skipped（未採用など verify対象外）。
install は一切実行しない。health_cmd は --health 指定時のみ実行する
（ネットワーク・サービスに触るため既定では走らせない）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import yaml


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
    if tool.get("status") == "not-adopted" or not tool.get("verify_cmd"):
        return {"name": name, "state": "skipped",
                "detail": tool.get("status", "")}
    presence = tool.get("presence") or []
    missing = [p for p in presence
               if not Path(p).expanduser().exists()]
    if missing:
        return {"name": name, "state": "absent",
                "detail": "missing: " + ", ".join(missing)}
    state, detail = "present", ""
    pin = str(tool.get("version", "unpinned"))
    if tool.get("version_cmd"):
        code, out = _run(tool["version_cmd"])
        actual = out.splitlines()[-1].strip() if out else ""
        if code != 0:
            state, detail = "version-fail", actual
        elif pin != "unpinned" and pin not in actual:
            state, detail = "version-mismatch", f"pin={pin} actual={actual}"
        else:
            state, detail = "version-ok", actual
    if health and tool.get("health_cmd"):
        code, out = _run(tool["health_cmd"])
        if code == 0:
            state = "health-ok"
        else:
            state, detail = "health-fail", out.splitlines()[-1] if out else ""
    return {"name": name, "state": state, "detail": detail}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="verify tools-registry state")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--health", action="store_true",
                    help="health_cmd も実行する（サービスに触る）")
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()
    rows = [check_tool(t, health=args.health) for t in load_registry(repo)]
    width = max(len(r["name"]) for r in rows)
    for r in rows:
        print(f"{r['name']:<{width}}  {r['state']:<16}  {r['detail']}")
    bad = [r for r in rows if r["state"].endswith(("fail", "mismatch"))]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
