#!/usr/bin/env python3
"""公開コード正本から private instance へ pin 付き取り込み。

正本の分担（README「正本の分担」参照）:
- 公開 repo = コード正本（tools/ workers/ tests/ templates/ 汎用 docs・
  rules・skills・connectors 等）。コード変更は公開側で直接行う。
- private instance = 実データ正本（memory/ agents/ config/ index/
  decisions/ と instance 固有文書）。このツールは実データパスに触らない。

取り込み対象は export_public.ALLOWLIST（コードパスの定義）から
INSTANCE_OWNED（instance 側の値を持つため上書き禁止）を除いたもの。
export（private -> public）は廃止方向で、export_public.py は公開側の
混入検査ツールとしてのみ残す。

使い方:
  # 初回は公開 clone 側から実行する（instance 側に本ツールが無いため）
  python3 <public>/tools/import_code.py --source <public> --target <instance> --dry-run
  python3 <public>/tools/import_code.py --source <public> --target <instance>
  # 取り込み済みコードの改変検知（manifest との hash 照合）
  python3 tools/import_code.py --target . --check

安全策:
- source は git commit（--ref、既定 HEAD）に pin し、その tree の内容だけを
  取り込む。source worktree の未commit変更は混ざらない。
- target の取り込み対象パスに未commit変更があれば中止する
  （--allow-dirty で明示的に上書き可）。
- 削除はしない。公開側に無い instance 固有ファイルは残し、一覧だけ出す。
- .github/workflows は既定で取り込まない（schedule 付き workflow が
  instance 側で発火するため）。必要な場合のみ --include-workflows。
- 取り込み元 commit と各ファイルの sha256 を
  <target>/config/code-pin.json に記録する。
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_public import ALLOWLIST, EXCLUDES  # noqa: E402

# allowlist に含まれるが instance 側の実値を持つため取り込まないパス。
# (glob, 理由)
INSTANCE_OWNED: tuple[tuple[str, str], ...] = (
    ("ownership.yaml", "designated 等の instance 値を含む"),
    ("config/**", "hosts/modes/hooks 等の instance 設定"),
    ("AGENTS.md", "運用 hot ファイル。instance 固有参照を含む"),
    ("tools-registry/**", "instance のツール導入状態を記録する台帳"),
    ("templates/public-README.md", "公開用 README テンプレート。instance の README は別物"),
)

# 既定で取り込まないが --include-workflows で取り込めるパス。
WORKFLOW_PATHS: tuple[str, ...] = (".github/workflows/*.yml",)

MANIFEST_REL = "config/code-pin.json"


def _matches(rel: str, pattern: str) -> bool:
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return rel == prefix or rel.startswith(prefix + "/")
    return fnmatch.fnmatch(rel, pattern)


def is_code_path(rel: str, include_workflows: bool = False) -> bool:
    """公開コード正本から取り込む対象か。"""
    if rel == MANIFEST_REL:
        return False
    if not any(_matches(rel, pat) for pat, _ in ALLOWLIST):
        return False
    if any(_matches(rel, pat) for pat, _ in EXCLUDES):
        return False
    if any(_matches(rel, pat) for pat, _ in INSTANCE_OWNED):
        return False
    if not include_workflows and any(
            _matches(rel, pat) for pat in WORKFLOW_PATHS):
        return False
    return True


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True).stdout


def source_tree(source: Path, ref: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """pin 先 commit と {path: (mode, blob_sha)} を返す。"""
    commit = _git(source, "rev-parse", f"{ref}^{{commit}}").decode().strip()
    out = _git(source, "ls-tree", "-r", "-z", commit).decode()
    tree: dict[str, tuple[str, str]] = {}
    for entry in out.split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode, _type, sha = meta.split()
        tree[path] = (mode, sha)
    return commit, tree


def dirty_paths(target: Path) -> set[str]:
    """target worktree の未commit変更パス（git 管理下でなければ空）。"""
    try:
        out = _git(target, "status", "--porcelain", "-z").decode()
    except subprocess.CalledProcessError:
        return set()
    paths: set[str] = set()
    entries = out.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        paths.add(path)
        if "R" in status or "C" in status:
            i += 1  # rename/copy の旧パスを読み飛ばす
    return paths


def plan(source: Path, target: Path, ref: str = "HEAD",
         include_workflows: bool = False,
         excludes: tuple[str, ...] = ()) -> dict:
    """取り込み計画を作る（書き込みはしない）。"""
    commit, tree = source_tree(source, ref)
    selected = sorted(
        p for p in tree
        if is_code_path(p, include_workflows)
        and not any(_matches(p, pat) for pat in excludes))
    added, updated, unchanged = [], [], []
    for rel in selected:
        dest = target / rel
        blob = _git(source, "cat-file", "blob", tree[rel][1])
        if not dest.is_file() or dest.is_symlink():
            added.append(rel)
        elif dest.read_bytes() == blob:
            unchanged.append(rel)
        else:
            updated.append(rel)
    # instance 側にだけあるコードパス（削除せず報告のみ）
    instance_only = []
    if (target / ".git").exists():
        tracked = _git(target, "ls-files", "-z").decode().split("\0")
        instance_only = sorted(
            p for p in tracked if p and p not in tree
            and is_code_path(p, include_workflows=True))
    dirty = dirty_paths(target)
    conflicts = sorted(dirty & set(added + updated))
    return {
        "commit": commit, "tree": tree, "selected": selected,
        "added": added, "updated": updated, "unchanged": unchanged,
        "instance_only": instance_only, "conflicts": conflicts,
    }


def apply(source: Path, target: Path, planned: dict,
          source_label: str) -> dict:
    """計画を適用し manifest を書く。"""
    hashes: dict[str, str] = {}
    for rel in planned["selected"]:
        mode, sha = planned["tree"][rel]
        blob = _git(source, "cat-file", "blob", sha)
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_symlink():
            dest.unlink()
        dest.write_bytes(blob)
        dest.chmod(0o755 if mode == "100755" else 0o644)
        hashes[rel] = hashlib.sha256(blob).hexdigest()
    manifest = {
        "schema": 1,
        "source": source_label,
        "commit": planned["commit"],
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "files": hashes,
    }
    manifest_path = target / MANIFEST_REL
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
        + "\n", encoding="utf-8")
    return manifest


def check(target: Path) -> dict:
    """manifest と現状を照合し、改変・欠落を返す。"""
    manifest_path = target / MANIFEST_REL
    if not manifest_path.is_file():
        return {"ok": False, "error": f"manifest が無い: {MANIFEST_REL}"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    modified, missing = [], []
    for rel, sha in sorted(manifest.get("files", {}).items()):
        path = target / rel
        if not path.is_file():
            missing.append(rel)
        elif hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            modified.append(rel)
    return {"ok": not modified and not missing,
            "commit": manifest.get("commit"),
            "modified": modified, "missing": missing}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="公開コード正本から pin 付き取り込み")
    ap.add_argument("--source", help="公開 repo の clone（取り込み元）")
    ap.add_argument("--target", required=True, help="private instance")
    ap.add_argument("--ref", default="HEAD", help="pin する source の ref")
    ap.add_argument("--dry-run", action="store_true",
                    help="計画だけ表示して書かない")
    ap.add_argument("--check", action="store_true",
                    help="manifest と現状の照合のみ")
    ap.add_argument("--include-workflows", action="store_true",
                    help=".github/workflows も取り込む（schedule 発火に注意）")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="target の未commit変更を上書きしてよい")
    ap.add_argument("--exclude", action="append", default=[],
                    help="取り込みから外す glob（複数可）")
    args = ap.parse_args(argv)
    target = Path(args.target).resolve()

    if args.check:
        result = check(target)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if not args.source:
        ap.error("--source が必要（--check 時を除く）")
    source = Path(args.source).resolve()
    if source == target:
        print("source と target が同じ", file=sys.stderr)
        return 2

    planned = plan(source, target, ref=args.ref,
                   include_workflows=args.include_workflows,
                   excludes=tuple(args.exclude))
    print(f"pin commit: {planned['commit']}")
    print(f"対象 {len(planned['selected'])} 件: "
          f"新規 {len(planned['added'])} / 更新 {len(planned['updated'])} / "
          f"同一 {len(planned['unchanged'])}")
    for label, key in (("新規", "added"), ("更新", "updated"),
                       ("instance 固有（残す）", "instance_only")):
        for rel in planned[key]:
            print(f"  {label}: {rel}")
    if planned["conflicts"] and not args.allow_dirty:
        print("中止: 取り込み対象に未commit変更がある"
              "（commit/stash するか --allow-dirty）", file=sys.stderr)
        for rel in planned["conflicts"]:
            print(f"  conflict: {rel}", file=sys.stderr)
        return 1
    if args.dry_run:
        print("dry-run: 何も書いていない")
        return 0
    apply(source, target, planned, source_label=str(source))
    print(f"取り込み完了。manifest: {MANIFEST_REL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
