#!/usr/bin/env python3
"""outbox_manifest.py - Delegate-side helper (runs inside AGY environment).

Conforms to SPEC.md v1.0 §3.1, §3.2, §3.3.
Scans outbox/ recursively, writes outbox/MANIFEST.json, and prints DELIVERY block.
Also supports REEMIT duty via --reemit <path>.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


def compute_file_sha256(filepath: str) -> str:
    """Computes lowercase sha256 hex digest for a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def scan_outbox(outbox_dir: str) -> List[Dict[str, Any]]:
    """Recursively scans outbox_dir for deliverables.

    Returns a sorted list of dicts: {'path': rel_path, 'bytes': size, 'sha256': hex}.
    Excludes MANIFEST.json and obeys POSIX path formatting.
    """
    outbox_path = Path(outbox_dir).resolve()
    if not outbox_path.exists():
        return []

    files_info: List[Dict[str, Any]] = []

    for root, dirs, files in os.walk(outbox_path):
        # Sort directories and files for deterministic traversal
        dirs.sort()
        files.sort()

        for filename in files:
            full_path = Path(root) / filename
            try:
                rel_path = full_path.relative_to(outbox_path)
            except ValueError:
                continue

            posix_path = rel_path.as_posix()
            if posix_path == "MANIFEST.json":
                continue

            # Check that path does not have '..' or start with '/'
            if posix_path.startswith("/") or ".." in rel_path.parts:
                continue

            file_size = full_path.stat().st_size
            sha256_hash = compute_file_sha256(str(full_path))

            files_info.append(
                {
                    "path": posix_path,
                    "bytes": file_size,
                    "sha256": sha256_hash,
                }
            )

    files_info.sort(key=lambda x: x["path"])
    return files_info


def generate_manifest_dict(outbox_dir: str) -> Dict[str, Any]:
    """Generates the MANIFEST.json structure conforming to §3.2."""
    files = scan_outbox(outbox_dir)
    return {
        "version": 1,
        "files": files,
    }


def format_delivery_block(files_info: List[Dict[str, Any]]) -> str:
    """Formats the DELIVERY block conforming to §3.3."""
    compact_entries = [
        {"p": f["path"], "b": f["bytes"], "s": f["sha256"]}
        for f in files_info
    ]
    # Compact JSON, no extraneous spaces
    compact_json = json.dumps(compact_entries, separators=(",", ":"), ensure_ascii=False)
    return f"DELIVERY-MANIFEST-BEGIN\n{compact_json}\nDELIVERY-MANIFEST-END"


def write_manifest(outbox_dir: str, manifest_dict: Dict[str, Any]) -> str:
    """Writes outbox/MANIFEST.json."""
    os.makedirs(outbox_dir, exist_ok=True)
    manifest_file = os.path.join(outbox_dir, "MANIFEST.json")
    with open(manifest_file, "w", encoding="utf-8") as f:
        json.dump(manifest_dict, f, indent=2, ensure_ascii=False)
        f.write("\n")
    return manifest_file


def handle_reemit(outbox_dir: str, rel_path: str) -> int:
    """Handles REEMIT duty for a single file according to §3.1.3 and §3.4."""
    # Ensure reemit module can be imported
    try:
        import reemit
    except ImportError:
        # Check current script directory
        script_dir = os.path.dirname(os.path.abspath(__file__))
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import reemit

    # Clean relative path
    norm_path = os.path.normpath(rel_path).replace("\\", "/")
    if norm_path.startswith("/") or ".." in norm_path.split("/"):
        print(f"REEMIT-REFUSED {rel_path} invalid-path")
        return 1

    target_file = os.path.join(outbox_dir, norm_path)
    if not os.path.isfile(target_file):
        print(f"REEMIT-REFUSED {rel_path} not-found")
        return 1

    file_size = os.path.getsize(target_file)
    if file_size > reemit.MAX_REEMIT_BYTES:
        print(reemit.build_reemit_refusal(norm_path, "too-large"), end="")
        return 0

    with open(target_file, "rb") as f:
        content = f.read()

    output = reemit.build_reemit_chunks(norm_path, content, check_max_size=True)
    print(output, end="")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Scan outbox/, generate MANIFEST.json, and emit DELIVERY block."
    )
    parser.add_argument(
        "dir",
        nargs="?",
        default="./outbox",
        help="Path to outbox directory (default: ./outbox)",
    )
    parser.add_argument(
        "--outbox",
        dest="outbox_opt",
        default=None,
        help="Explicit outbox directory override",
    )
    parser.add_argument(
        "--reemit",
        metavar="PATH",
        help="Perform REEMIT duty for PATH (relative to outbox) and exit",
    )

    args = parser.parse_args(argv)
    outbox_dir = args.outbox_opt or args.dir

    if args.reemit:
        return handle_reemit(outbox_dir, args.reemit)

    manifest_dict = generate_manifest_dict(outbox_dir)
    write_manifest(outbox_dir, manifest_dict)

    delivery_block = format_delivery_block(manifest_dict["files"])
    print(delivery_block)
    return 0


if __name__ == "__main__":
    sys.exit(main())
