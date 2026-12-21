"""KEY=VALUE env ファイルの読み取り（標準ライブラリのみ）。

client.py / verify_adoption.py で共有する。source はしない。
"""
from __future__ import annotations

import os
from pathlib import Path


def parse_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE 形式の env ファイルを読む。# コメントと空行、export 接頭辞可。"""
    out: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def expand_path(value: str) -> Path:
    return Path(os.path.expandvars(value)).expanduser()
