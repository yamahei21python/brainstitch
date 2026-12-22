"""git コマンドの共通ヘルパ（決定論・秘密を含む URL は呼び出し側で扱う）。"""
from __future__ import annotations

import subprocess
from pathlib import Path


def git_run(repo: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=check)


def git_stdout(repo: Path, *args: str) -> str | None:
    result = git_run(repo, *args)
    if result.returncode != 0:
        return None
    return result.stdout.strip()
