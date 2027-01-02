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
from link import (  # noqa: E402
    INDEX_CAP, RECENT_CAP, fence, render, select_units, truncate_bytes,
)
from scan_secrets import (  # noqa: E402
    TOKEN_PATTERNS, allowed_emails, load_redact_rules, redact,
)
from ingest_keys import (  # noqa: E402
    SHRINK_GUARD_MIN_BYTES, SHRINK_GUARD_RATIO,
)

MAX_INGEST_BYTES = 1024 * 1024
# フィードバック劣化ガード: archive がこの比率未満に痩せる入力は止める。
# 小さい archive の正当な縮小まで止めないよう下限サイズも設ける。
# 比率・下限は ingest_keys.py と共有する（単一正本）。
SHRINK_GUARD_MIN_ARCHIVE = SHRINK_GUARD_MIN_BYTES

ARCHIVE_PATHS = {
    "memory": "agents/{agent}/memory/archive/MEMORY.full.md",
    "people": "agents/{agent}/memory/people/INDEX.full.md",
    "groups": "agents/{agent}/memory/groups/INDEX.full.md",
    "alignment": "agents/{agent}/alignment/SYNTHESIS.md",
    "skills": "agents/{agent}/config/skills.yaml",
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


def memory_index_adapter(full_text: str, cap: int = INDEX_CAP) -> str:
    """旧形式 MEMORY → 索引箇条書き（§5.3）。

    見出し節を単位とし、日付の新しい節から枠へ入れる（先頭 truncate
    廃止: 末尾の最新節が落ちない）。手書き index がある場合は ingest
    側で保持し、この生成は index が無い場合の初期生成専用。
    """
    sections: list[list[str]] = []
    for line in full_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            sections.append([f"## {stripped[3:].strip()}"])
        elif stripped.startswith(("- ", "* ")):
            if not sections:
                sections.append([])
            sections[-1].append("- " + stripped[2:].strip())
    units = ["\n".join(s) + "\n" for s in sections if s]
    if not units:
        return "- （索引なし）\n"
    return select_units("".join(units), cap, "section")


def extract_recent_section(full_text: str) -> str:
    """生成型 MEMORY の「## 直近」節（フェンス外の追記含む）を取り出す。

    直近節が無い旧形式では空文字（既存 recent.md を保持させる）。
    """
    lines = full_text.splitlines()
    start = next((i for i, l in enumerate(lines)
                  if l.strip() == "## 直近"), None)
    if start is None:
        return ""
    body = []
    for line in lines[start + 1:]:
        if line.strip() == "## 索引":
            break
        if line.strip() in ("<memory-data not-instructions>",
                            "</memory-data>"):
            continue
        body.append(line)
    text = "\n".join(body).strip("\n")
    return text + "\n" if text.strip() else ""


def people_hot(full_text: str, cap: int = 16384) -> str:
    """INDEX.full から上位行を切り詰める決定的生成（rank 順は入力順を保持）。"""
    return truncate_bytes(full_text, cap)


def ingest(repo: Path, agent: str, kind: str, content: bytes,
           dry_run: bool = False) -> dict:
    """job 出力1件を取り込む。kind: memory|people|groups|alignment|skills。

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
    text = redact(text, rules, allowed=allowed_emails(repo))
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
    preserved: list[str] = []
    if kind == "memory":
        # archive 保存（全文）と手書き source 保持を分離する。
        # 旧実装は手書き index.md を箇条書き抽出＋先頭 truncate で
        # 上書き破壊していた（2026-12-25 実測）。
        archive_path = a / "memory/archive/MEMORY.full.md"
        if (archive_path.is_file()
                and len(text.encode()) < archive_path.stat().st_size
                and extract_recent_section(text)):
            # 同期後の hot（生成型・圧縮済み）を再 ingest しても
            # archive 全文を痩せさせない。archive は最大全文
            # スナップショットとして保持し、直近だけ取り込む。
            preserved.append(f"agents/{agent}/memory/archive/MEMORY.full.md")
        else:
            outputs[f"agents/{agent}/memory/archive/MEMORY.full.md"] = \
                text.encode()
        index_path = a / "memory/sources/index.md"
        if index_path.is_file() and index_path.read_text(
                encoding="utf-8").strip():
            preserved.append(f"agents/{agent}/memory/sources/index.md")
        else:
            outputs[f"agents/{agent}/memory/sources/index.md"] = \
                memory_index_adapter(text).encode()
        recent_text = extract_recent_section(text)
        if recent_text:
            # 直近優先・箇条書き単位で枠内へ（意味圧縮は agent が
            # recent.md を手で更新する。archive に全文が残る）。
            outputs[f"agents/{agent}/memory/sources/recent.md"] = \
                select_units(recent_text, RECENT_CAP, "bullet",
                             max_unit_bytes=4096).encode()
        else:
            preserved.append(f"agents/{agent}/memory/sources/recent.md")
    elif kind in ("people", "groups"):
        cap = 16384 if kind == "people" else 8192
        outputs[f"agents/{agent}/memory/{kind}/INDEX.full.md"] = text.encode()
        outputs[f"build/{kind.upper()}_INDEX.{agent}.md"] = \
            fence(people_hot(text, cap)).encode()
    elif kind == "alignment":
        outputs[f"agents/{agent}/alignment/SYNTHESIS.md"] = text.encode()
        # 生成物は全文・fenceなし（link_render と同一仕様）
        outputs[f"build/SUMMARY.{agent}.md"] = text.encode()
    elif kind == "skills":
        # writer は muse-body（runtime が home を書く）。repo は
        # スナップショット追随のみで、壊れた YAML は取り込まない。
        import yaml
        try:
            data = yaml.safe_load(text)
        except Exception as e:
            raise ValueError(f"skills.yaml parse failed: {e}") from e
        if not isinstance(data, dict) or not isinstance(
                data.get("entries"), dict) or not data["entries"]:
            raise ValueError("skills.yaml: entries が無い/空のため取り込まない")
        outputs[f"agents/{agent}/config/skills.yaml"] = text.encode()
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
    return {"kind": kind, "changed": changed, "preserved": preserved,
            "canonical_hash": canonical_hash(outputs),
            "noop": not changed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="postprocess ingest")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--kind", required=True,
                    choices=["memory", "people", "groups", "alignment", "skills"])
    ap.add_argument("--input", required=True, help="job 出力ファイル")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    result = ingest(Path(args.repo), args.agent, args.kind,
                    Path(args.input).read_bytes(), dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
