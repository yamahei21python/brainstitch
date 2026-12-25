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
- instance 側で先行改変したコード（skill 等）が取り込みで巻き戻らないよう、
  <target>/config/code-import-excludes.txt（1行1glob、# はコメント）を
  既定で読み、一致するパスを取り込み対象から外す。config/ 配下は
  INSTANCE_OWNED なので、このファイル自体が上書きされることはない。
  --exclude の glob と併用できる（--ignore-exclude-file で無効化可）。
- 上書き対象（更新）ファイルで instance 側の最終更新（git commit 時刻、
  無ければ mtime）が source 側（pin commit 時点でそのパスを最後に触った
  commit 時刻）より新しい場合は警告を出す（dry-run・実行時とも）。
  加えて、既存 manifest（config/code-pin.json）と実ツリーが食い違う
  上書き対象（manifest の hash と不一致、または manifest に無い）も
  時刻によらず警告する。pin の commit だけ手で進めて実ツリーが旧いまま
  といった乖離を、時刻比較だけでは見落とすため。manifest が無い初回
  取り込みではこの判定はしない。
  既定は警告のみで止めない。--strict を付けると警告時に中止する。
- pin bump（manifest の commit 更新）は手編集せず、必ず本ツールの
  実 import で行う。手で commit だけ進めると manifest と実ツリーが
  乖離し、次回取り込みで上記警告（--strict では中止）の対象になる。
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
from brain_common import atomic_write  # noqa: E402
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

# instance 側の恒常的な取り込み除外リスト（1行1glob、# コメント可）。
# config/ 配下なので取り込みで上書きされない。
EXCLUDES_FILE_REL = "config/code-import-excludes.txt"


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


def load_exclude_file(target: Path) -> tuple[str, ...]:
    """<target>/config/code-import-excludes.txt の glob 一覧（無ければ空）。

    1行1glob。空行と # で始まる行は無視する。行末コメントは扱わない
    （glob に # を含められるようにするため）。
    """
    path = target / EXCLUDES_FILE_REL
    if not path.is_file():
        return ()
    patterns = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            patterns.append(line)
    return tuple(patterns)


def _last_commit_time(repo: Path, ref: str, rel: str) -> int | None:
    """ref 時点で rel を最後に触った commit の時刻（epoch 秒）。無ければ None。"""
    try:
        out = _git(repo, "log", "-1", "--format=%ct", ref, "--", rel)
    except subprocess.CalledProcessError:
        return None
    out = out.decode().strip()
    return int(out) if out.isdigit() else None


def _instance_update_time(target: Path, rel: str) -> int | None:
    """instance 側ファイルの最終更新時刻（epoch 秒）。

    git 管理下なら最終 commit 時刻（checkout で mtime が新しくなる
    誤警告を避ける）。未commit・git 外なら mtime。
    """
    committed = _last_commit_time(target, "HEAD", rel)
    if committed is not None:
        return committed
    dest = target / rel
    return int(dest.stat().st_mtime) if dest.is_file() else None


def _manifest_files(target: Path) -> dict | None:
    """既存 manifest の files（無ければ None、壊れていれば空 dict）。"""
    path = target / MANIFEST_REL
    if not path.is_file():
        return None
    try:
        files = json.loads(path.read_text(encoding="utf-8")).get("files")
    except (OSError, ValueError, AttributeError):
        return {}
    return files if isinstance(files, dict) else {}


def newer_instance_warnings(source: Path, target: Path, commit: str,
                            updated: list[str]) -> list[dict]:
    """上書き対象のうち巻き戻し疑いがあるもの。

    - instance 側の方が新しい（時刻比較）
    - 既存 manifest と実ツリーが食い違う（hash 不一致 / manifest に無い）。
      pin だけ手で進めた・instance 側で先行改変した等の乖離は時刻が
      旧くても上書きで消えるため、時刻によらず警告する。
    """
    manifest = _manifest_files(target)
    warnings = []
    for rel in updated:
        source_time = _last_commit_time(source, commit, rel)
        instance_time = _instance_update_time(target, rel)
        reasons = []
        if (source_time is not None and instance_time is not None
                and instance_time > source_time):
            reasons.append("instance-newer")
        if manifest is not None:
            dest = target / rel
            actual = (hashlib.sha256(dest.read_bytes()).hexdigest()
                      if dest.is_file() and not dest.is_symlink() else None)
            if rel not in manifest:
                reasons.append("manifest-missing")
            elif actual != manifest[rel]:
                reasons.append("manifest-mismatch")
        if reasons:
            warnings.append({
                "path": rel,
                "reasons": reasons,
                "instance_time": (datetime.fromtimestamp(
                    instance_time, timezone.utc).isoformat()
                    if instance_time is not None else None),
                "source_time": (datetime.fromtimestamp(
                    source_time, timezone.utc).isoformat()
                    if source_time is not None else None),
            })
    return warnings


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
         excludes: tuple[str, ...] = (),
         use_exclude_file: bool = True) -> dict:
    """取り込み計画を作る（書き込みはしない）。

    除外 glob は --exclude 相当の excludes と、instance 側
    config/code-import-excludes.txt（use_exclude_file 時）の和集合。
    """
    commit, tree = source_tree(source, ref)
    file_excludes = load_exclude_file(target) if use_exclude_file else ()
    all_excludes = tuple(excludes) + file_excludes
    candidates = sorted(
        p for p in tree if is_code_path(p, include_workflows))
    excluded = [p for p in candidates
                if any(_matches(p, pat) for pat in all_excludes)]
    selected = [p for p in candidates if p not in set(excluded)]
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
    warnings = newer_instance_warnings(source, target, commit, updated)
    return {
        "commit": commit, "tree": tree, "selected": selected,
        "added": added, "updated": updated, "unchanged": unchanged,
        "instance_only": instance_only, "conflicts": conflicts,
        "excluded": excluded, "file_excludes": file_excludes,
        "warnings": warnings,
    }


def apply(source: Path, target: Path, planned: dict,
          source_label: str) -> dict:
    """計画を適用し manifest を書く。

    ファイルは atomic_write で1つずつ置換し、manifest は最後に書く
    （途中で落ちても書きかけのファイルを残さない）。manifest 更新前に
    落ちた場合は旧 manifest と実ツリーの不一致を --check が検出できる。
    """
    hashes: dict[str, str] = {}
    for rel in planned["selected"]:
        mode, sha = planned["tree"][rel]
        blob = _git(source, "cat-file", "blob", sha)
        dest = target / rel
        if dest.is_symlink():
            dest.unlink()
        atomic_write(dest, blob, mode=0o755 if mode == "100755" else 0o644)
        hashes[rel] = hashlib.sha256(blob).hexdigest()
    manifest = {
        "schema": 1,
        "source": source_label,
        "commit": planned["commit"],
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "files": hashes,
    }
    manifest_path = target / MANIFEST_REL
    atomic_write(
        manifest_path,
        (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
         + "\n").encode("utf-8"))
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
                    help="取り込みから外す glob（複数可）。"
                         f"{EXCLUDES_FILE_REL} と併用される")
    ap.add_argument("--ignore-exclude-file", action="store_true",
                    help=f"{EXCLUDES_FILE_REL} を読まない")
    ap.add_argument("--strict", action="store_true",
                    help="巻き戻し警告対象（instance が新しい / manifest "
                         "と実ツリーが食い違う）があれば中止する"
                         "（既定は警告のみ）")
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
                   excludes=tuple(args.exclude),
                   use_exclude_file=not args.ignore_exclude_file)
    print(f"pin commit: {planned['commit']}")
    print(f"対象 {len(planned['selected'])} 件: "
          f"新規 {len(planned['added'])} / 更新 {len(planned['updated'])} / "
          f"同一 {len(planned['unchanged'])} / "
          f"除外 {len(planned['excluded'])}")
    for label, key in (("新規", "added"), ("更新", "updated"),
                       ("除外", "excluded"),
                       ("instance 固有（残す）", "instance_only")):
        for rel in planned[key]:
            print(f"  {label}: {rel}")
    for warning in planned["warnings"]:
        print(f"警告: 上書きで巻き戻る可能性: {warning['path']} "
              f"(reasons={','.join(warning.get('reasons') or [])}, "
              f"instance {warning['instance_time']}, "
              f"source {warning['source_time']})。"
              f"除外するなら {EXCLUDES_FILE_REL} へ追記",
              file=sys.stderr)
    if planned["warnings"] and args.strict:
        print("中止: --strict 指定のため警告対象を上書きしない",
              file=sys.stderr)
        return 1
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
