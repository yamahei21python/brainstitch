"""connectors manifest 生成（#54）。

文書正本 `connectors/<name>/CONNECTOR.md` と helper 配布物
`tools-dist/connectors/<name>/` を突合し、名前・文書・helper・
sha256・不整合（文書のみ / helperのみ）を `connectors/manifest.yaml`
へ決定論的に生成する。秘密の値は読まない（hash とサイズのみ）。

使い方:
  python tools/connectors_manifest.py --repo .          # 生成して書く
  python tools/connectors_manifest.py --repo . --check  # 乖離があれば exit 1
  python tools/connectors_manifest.py --repo . --stdout # 書かずに表示
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write  # noqa: E402

MANIFEST_REL = "connectors/manifest.yaml"
DOC_ROOT = "connectors"
HELPER_ROOT = "tools-dist/connectors"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_entry(repo: Path, path: Path) -> dict:
    return {
        "path": path.relative_to(repo).as_posix(),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
    }


def _helper_files(helper_dir: Path) -> list[Path]:
    return sorted(
        p for p in helper_dir.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
        and p.suffix != ".pyc")


def build_manifest(repo: Path) -> dict:
    repo = Path(repo)
    doc_root = repo / DOC_ROOT
    helper_root = repo / HELPER_ROOT
    doc_names = ({d.name for d in doc_root.iterdir() if d.is_dir()}
                 if doc_root.is_dir() else set())
    helper_names = ({d.name for d in helper_root.iterdir() if d.is_dir()}
                    if helper_root.is_dir() else set())
    connectors = []
    for name in sorted(doc_names | helper_names):
        doc = doc_root / name / "CONNECTOR.md"
        helper_dir = helper_root / name
        helpers = (_helper_files(helper_dir)
                   if helper_dir.is_dir() else [])
        has_doc = doc.is_file()
        has_helper = bool(helpers)
        if has_doc and has_helper:
            status = "both"
        elif has_doc:
            status = "doc-only"
        elif has_helper:
            status = "helper-only"
        else:
            status = "empty"
        connectors.append({
            "name": name,
            "status": status,
            "doc": _file_entry(repo, doc) if has_doc else None,
            "helpers": [_file_entry(repo, p) for p in helpers],
        })
    summary = {
        "total": len(connectors),
        "both": sum(1 for c in connectors if c["status"] == "both"),
        "doc_only": [c["name"] for c in connectors
                     if c["status"] == "doc-only"],
        "helper_only": [c["name"] for c in connectors
                        if c["status"] == "helper-only"],
        "empty": [c["name"] for c in connectors
                  if c["status"] == "empty"],
        "helper_files": sum(len(c["helpers"]) for c in connectors),
    }
    return {
        "version": 1,
        "generated_by": "tools/connectors_manifest.py",
        "doc_root": DOC_ROOT,
        "helper_root": HELPER_ROOT,
        "summary": summary,
        "connectors": connectors,
    }


def render(manifest: dict) -> str:
    head = ("# 生成物。手編集しない。再生成: "
            "python tools/connectors_manifest.py --repo .\n")
    return head + yaml.safe_dump(manifest, allow_unicode=True,
                                 sort_keys=False)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="connectors manifest 生成")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--check", action="store_true",
                    help="既存 manifest との乖離を検査（書かない）")
    ap.add_argument("--stdout", action="store_true",
                    help="書かずに標準出力へ出す")
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    text = render(build_manifest(repo))
    target = repo / MANIFEST_REL
    if args.stdout:
        print(text, end="")
        return 0
    if args.check:
        current = (target.read_text(encoding="utf-8")
                   if target.is_file() else None)
        if current == text:
            print(f"connectors manifest: up to date ({MANIFEST_REL})")
            return 0
        print(f"connectors manifest: STALE ({MANIFEST_REL}) "
              "再生成: python tools/connectors_manifest.py --repo .",
              file=sys.stderr)
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, text.encode("utf-8"))
    summary = build_manifest(repo)["summary"]
    print(f"connectors manifest: wrote {MANIFEST_REL} "
          f"total={summary['total']} both={summary['both']} "
          f"doc_only={len(summary['doc_only'])} "
          f"helper_only={len(summary['helper_only'])} "
          f"helper_files={summary['helper_files']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
