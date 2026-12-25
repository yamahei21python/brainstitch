#!/usr/bin/env python3
"""fresh-clone から動く private instance を作る one-command bootstrap。

public コード一式を target へコピーし、`fixtures/sample-instance/` の
サンプル instance（config/ agents/ memory/、プレースホルダのみ）を重ねる。
秘密・実データはコピーしない（public に存在しないため）。既存の空でない
target は上書きしない。

使い方:
  python3 tools/bootstrap.py --target ../my-instance
  python3 tools/bootstrap.py --source . --target /tmp/sample-instance
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

IGNORE = shutil.ignore_patterns(
    ".git", "build", "dist", "__pycache__", "*.pyc", ".DS_Store",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv", "node_modules",
    "*.egg-info", ".wrangler",
    # 旧サンプルfact（ULID形式でない削除候補）を新規instanceへ伝播させない
    "sample-fact-*.md")

# サンプル instance のうち target ルートへ重ねるもの。
# README.md 等の説明文書で public 側のファイルを上書きしない。
SAMPLE_OVERLAY = ("agents", "config", "memory", "SOUL.md", "USER.md")


def _init_managed_skills(target: Path) -> list[str]:
    """managed_skills 認可リストを同梱 skill の表明から初期化する。

    validate は instance で managed 不一致を error にするため、サンプル
    の空リストのままでは新規 instance が最初から落ちる。同梱された
    managed=true（retired 除く）を初期値とし、以後の追加・削除は
    instance 側で明示的に編集する。
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_skill_duplicates import managed_report
    managed = managed_report(target)["skill_yaml_managed_true"]
    brain = target / "config" / "brain.yaml"
    if brain.is_file():
        text = brain.read_text(encoding="utf-8")
        line = "managed_skills: [" + ", ".join(managed) + "]"
        text, n = re.subn(r"^managed_skills:.*$", line, text, flags=re.M)
        if n == 0:
            text = text.rstrip("\n") + "\n" + line + "\n"
        brain.write_text(text, encoding="utf-8")
    return managed


def _copy(source: Path, target: Path) -> None:
    shutil.copytree(source, target, ignore=IGNORE, symlinks=False)


def bootstrap(source: Path, target: Path, init_git: bool = False) -> dict:
    source = Path(source).resolve()
    target = Path(target).resolve()
    if not (source / "tools" / "validate.py").is_file():
        raise FileNotFoundError(f"public repo に見えない: {source}")
    sample = source / "fixtures" / "sample-instance"
    if not sample.is_dir():
        raise FileNotFoundError(f"sample instance が無い: {sample}")
    if target == source or source in target.parents:
        raise ValueError("target は source の外を指定すること（再帰コピー防止）")
    if target.exists() and any(target.iterdir()):
        raise FileExistsError(f"target が空でない: {target}")
    if target.exists():
        target.rmdir()
    _copy(source, target)
    # サンプル instance をルートへ重ねる（config/・agents/・memory/・
    # ルートの SOUL.md / USER.md）
    for name in SAMPLE_OVERLAY:
        item = sample / name
        if item.is_dir():
            shutil.copytree(item, target / name, dirs_exist_ok=True,
                            ignore=IGNORE)
        elif item.is_file():
            shutil.copyfile(item, target / name)
    managed = _init_managed_skills(target)
    if init_git:
        subprocess.run(["git", "-C", str(target), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(target), "config", "user.name",
                        "brainstitch"], check=True)
        subprocess.run(["git", "-C", str(target), "config", "user.email",
                        "brainstitch@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(target), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(target), "commit", "-qm",
                        "bootstrap: public toolkit + sample instance"], check=True)
    files = sum(1 for p in target.rglob("*")
                if p.is_file() and ".git" not in p.parts)
    return {"target": str(target), "files": files, "init_git": init_git,
            "managed_skills": managed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="fresh-clone instance bootstrap")
    ap.add_argument("--source", default=str(Path(__file__).resolve().parent.parent),
                    help="public リポジトリ（既定: このスクリプトの repo）")
    ap.add_argument("--target", required=True, help="作成先（空または未存在）")
    ap.add_argument("--init-git", action="store_true",
                    help="git init と初回 commit まで行う")
    args = ap.parse_args(argv)
    try:
        result = bootstrap(Path(args.source), Path(args.target),
                           init_git=args.init_git)
    except (OSError, ValueError) as e:
        print(f"bootstrap: ERROR {e}", file=sys.stderr)
        return 1
    print(f"bootstrap: created {result['target']} "
          f"({result['files']} files, git={result['init_git']})")
    print("next: python3 tools/doctor.py --repo .")
    print("      edit fixtures placeholder (example-agent / example-user), "
          "and never commit secrets")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
