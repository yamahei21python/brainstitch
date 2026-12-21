"""postprocess / ingest（DESIGN §5.3、FR-6）。雛形＋冪等 hash。

生成型固定パスへの job 出力を cold archive/source へ取り込み、build を正規形へ戻す。
冪等性: 同じ入力で正規化 tracked 出力と build の canonical hash が一致する。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, sha256_bytes  # noqa: E402
from link import fence, render, truncate_bytes  # noqa: E402
from scan_secrets import TOKEN_PATTERNS, load_redact_rules, redact  # noqa: E402

MAX_INGEST_BYTES = 1024 * 1024
# フィードバック劣化ガード: archive がこの比率未満に痩せる入力は止める。
# 小さい archive の正当な縮小まで止めないよう下限サイズも設ける。
SHRINK_GUARD_RATIO = 0.5
SHRINK_GUARD_MIN_ARCHIVE = 1024

ARCHIVE_PATHS = {
    "memory": "agents/{agent}/memory/archive/MEMORY.full.md",
    "people": "agents/{agent}/memory/people/INDEX.full.md",
    "groups": "agents/{agent}/memory/groups/INDEX.full.md",
    "alignment": "agents/{agent}/alignment/SYNTHESIS.md",
}


def canonical_hash(outputs: dict[str, bytes]) -> str:
    """tracked 出力＋build 出力の canonical blob hash（冪等性判定用）。"""
    h = sha256_bytes(b"")
    import hashlib
    digest = hashlib.sha256()
    for name in sorted(outputs):
        digest.update(name.encode())
        digest.update(b"\0")
        digest.update(outputs[name])
        digest.update(b"\0")
    return digest.hexdigest()


def memory_index_adapter(full_text: str, cap: int = 4096) -> str:
    """旧形式 MEMORY（Facts/Preferences/Detail Files）→ 索引箇条書き（§5.3）。"""
    lines = []
    for line in full_text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("- ", "* ")):
            lines.append("- " + stripped[2:].strip())
        elif stripped.startswith("## "):
            lines.append(f"## {stripped[3:].strip()}")
    if not lines:
        lines = ["- （索引なし）"]
    return truncate_bytes("\n".join(lines) + "\n", cap)


def people_hot(full_text: str, cap: int = 1843) -> str:
    """INDEX.full から上位行を切り詰める決定的生成（rank 順は入力順を保持）。"""
    return truncate_bytes(full_text, cap)


def ingest(repo: Path, agent: str, kind: str, content: bytes,
           dry_run: bool = False) -> dict:
    """job 出力1件を取り込む。kind: memory|people|groups|alignment。

    secret ヒット時は archive 化を中止して例外（呼び出し側が quarantine/通知）。
    戻り値に tracked 出力の canonical hash を含める（冪等性確認用）。
    """
    if len(content) > MAX_INGEST_BYTES:
        raise ValueError(f"ingest too large: {len(content)}B")
    text = content.decode("utf-8", errors="strict")
    for name, pat in TOKEN_PATTERNS:
        if pat.search(text):
            raise ValueError(f"secret[{name}] detected; archive aborted")
    rules = load_redact_rules(repo)
    text = redact(text, rules)
    if kind in ARCHIVE_PATHS:
        archive = repo / ARCHIVE_PATHS[kind].format(agent=agent)
        if archive.is_file():
            old = archive.stat().st_size
            new = len(text.encode())
            if old >= SHRINK_GUARD_MIN_ARCHIVE and new < old * SHRINK_GUARD_RATIO:
                # hot build 再ingest 等で cold が痩せる経路を止める。
                # 入力は退避し、archive/build は一切触らない。
                blocked = None
                if not dry_run:
                    blocked = (archive.parent /
                               f".shrink-blocked-{sha256_bytes(text.encode())[:12]}.md")
                    atomic_write(blocked, text.encode(), 0o600)
                return {"kind": kind, "changed": [], "noop": False,
                        "blocked": "shrink-guard",
                        "warning": (f"archive {old}B -> input {new}B "
                                    f"(<{SHRINK_GUARD_RATIO:.0%}); ingest stopped"),
                        "evacuated": str(blocked) if blocked else None,
                        "canonical_hash": canonical_hash(
                            {ARCHIVE_PATHS[kind].format(agent=agent):
                             archive.read_bytes()})}
    a = repo / "agents" / agent
    outputs: dict[str, bytes] = {}
    if kind == "memory":
        outputs[f"agents/{agent}/memory/archive/MEMORY.full.md"] = text.encode()
        outputs[f"agents/{agent}/memory/sources/index.md"] = \
            memory_index_adapter(text).encode()
    elif kind in ("people", "groups"):
        cap = 1843 if kind == "people" else 614
        outputs[f"agents/{agent}/memory/{kind}/INDEX.full.md"] = text.encode()
        outputs[f"build/{kind.upper()}_INDEX.{agent}.md"] = \
            fence(people_hot(text, cap)).encode()
    elif kind == "alignment":
        outputs[f"agents/{agent}/alignment/SYNTHESIS.md"] = text.encode()
        outputs[f"build/SUMMARY.{agent}.md"] = \
            fence(truncate_bytes(text, 1843)).encode()
    else:
        raise ValueError(f"unknown kind: {kind}")
    changed = []
    for rel, data in outputs.items():
        path = repo / rel
        if not path.is_file() or path.read_bytes() != data:
            changed.append(rel)
            if not dry_run:
                atomic_write(path, data)
    if kind == "memory" and not dry_run:
        render(repo, agent)  # recent 保持のまま build 再生成
    return {"kind": kind, "changed": changed,
            "canonical_hash": canonical_hash(outputs),
            "noop": not changed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="postprocess ingest")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--kind", required=True,
                    choices=["memory", "people", "groups", "alignment"])
    ap.add_argument("--input", required=True, help="job 出力ファイル")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    result = ingest(Path(args.repo), args.agent, args.kind,
                    Path(args.input).read_bytes(), dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
