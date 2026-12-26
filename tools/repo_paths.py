"""clone 役割の分離（authoring / deploy）。

- authoring clone: 編集・commit・publish 専用（dirty / ahead を許す）
- deploy clone:    origin/main 専用。render / content-sync / heal の元。
                   ローカル編集禁止。dirty を検出したら上書きせず停止する。

環境変数:
  MUSE_BRAIN_REPO           authoring clone（既存互換）
  MUSE_BRAIN_AUTHORING_REPO authoring clone の明示名（あれば優先）
  MUSE_BRAIN_DEPLOY_REPO    deploy clone（未設定なら ~/muse-brain-deploy）

~/.cache には置かない（消えてよい場所のため）。
"""
from __future__ import annotations

import os
from pathlib import Path

DEFAULT_AUTHORING = "~/muse-brain-curator"
DEFAULT_DEPLOY = "~/muse-brain-deploy"
DEPLOY_MARKER = ".muse-deploy-clone"


def _expand(value: str) -> Path:
    return Path(os.path.expandvars(value)).expanduser()


def authoring_repo(environ: dict | None = None) -> Path:
    env = os.environ if environ is None else environ
    value = env.get("MUSE_BRAIN_AUTHORING_REPO") or env.get("MUSE_BRAIN_REPO")
    return _expand(value) if value else _expand(DEFAULT_AUTHORING)


def deploy_repo(environ: dict | None = None) -> Path:
    env = os.environ if environ is None else environ
    value = env.get("MUSE_BRAIN_DEPLOY_REPO")
    return _expand(value) if value else _expand(DEFAULT_DEPLOY)


def is_deploy_clone(repo: Path, environ: dict | None = None) -> bool:
    """repo が deploy clone か（マーカーファイル or 既定パス一致で判定）。"""
    repo = Path(repo).expanduser()
    try:
        if (repo / DEPLOY_MARKER).is_file():
            return True
    except OSError:
        return False
    try:
        return repo.resolve() == deploy_repo(environ).resolve()
    except OSError:
        return False


def write_deploy_marker(repo: Path) -> Path:
    path = Path(repo) / DEPLOY_MARKER
    path.write_text("deploy clone: origin/main only, do not edit\n",
                    encoding="utf-8")
    return path


def dirty_paths(repo: Path) -> list[str]:
    import subprocess
    r = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain",
         "--untracked-files=all"],
        capture_output=True, text=True)
    if r.returncode != 0:
        return []
    rows = []
    for line in r.stdout.splitlines():
        if len(line) > 3:
            path = line[3:].strip().strip('"')
            # deploy marker 自体は untracked でも dirty 扱いしない
            # （移行手順で touch するだけの目印）。
            if path == DEPLOY_MARKER:
                continue
            rows.append(path)
    return rows


def assert_deploy_clean(repo: Path) -> dict:
    """deploy clone にローカル変更があれば ValueError（上書きしない）。"""
    if not is_deploy_clone(repo):
        return {"deploy": False, "dirty": []}
    dirty = dirty_paths(repo)
    if dirty:
        raise ValueError(
            "deploy clone is dirty (manual edits are forbidden; "
            "use the authoring clone): " + ", ".join(dirty[:10]))
    return {"deploy": True, "dirty": []}
