"""Phase 2: Markdown セクション digest と 3-way 競合検出（未配線）。

行単位ではなく見出しパスのセクション単位で sha256 を取り、base から
ours / theirs が同じセクションを別内容へ変えた場合だけ競合とする。
fenced code block 内の `#` は見出しとして扱わない。
"""
from __future__ import annotations

import hashlib
import re

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_PREAMBLE = "(preamble)"


def section_digests(text: str) -> dict[str, str]:
    """見出しパス -> 正規化セクション本文の sha256。"""
    sections: dict[str, list[str]] = {}
    stack: list[str] = []
    current = _PREAMBLE
    sections.setdefault(current, [])
    in_fence = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        if not in_fence:
            match = _HEADING.match(line)
            if match:
                level = len(match.group(1))
                title = match.group(2).strip()
                stack = stack[:level - 1] + [title]
                current = " > ".join(stack)
                sections.setdefault(current, [])
                continue
        sections.setdefault(current, []).append(line)
    out = {}
    for key, lines in sections.items():
        body = "\n".join(lines).strip()
        if key == _PREAMBLE and not body:
            continue
        out[key] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return out


def three_way_conflicts(base: str, ours: str, theirs: str) -> list[str]:
    """両側が base から異なる変更をしたセクションのキー一覧（sorted）。"""
    b = section_digests(base)
    o = section_digests(ours)
    t = section_digests(theirs)
    conflict = []
    for key in sorted(set(b) | set(o) | set(t)):
        bv, ov, tv = b.get(key), o.get(key), t.get(key)
        if ov == tv:
            continue
        if ov == bv or tv == bv:
            continue  # 片側だけの変更は競合ではない
        conflict.append(key)
    return conflict


def changed_sections(base: str, other: str) -> list[str]:
    """base から変更（追加・変更・削除）されたセクションキー。"""
    b = section_digests(base)
    o = section_digests(other)
    return sorted(k for k in set(b) | set(o) if b.get(k) != o.get(k))
