"""Phase 2: Markdown セクション digest と 3-way 競合検出（未配線）。

行単位ではなく見出しパスのセクション単位で sha256 を取り、base から
ours / theirs が同じセクションを別内容へ変えた場合だけ競合とする。

仕様:
- 見出し階層は (level, title) スタックで解決（H1 無しの `## A` は "A"）。
- 同名見出しパスは出現順に `[#2]`, `[#3]` を付けて一意化する。
  サフィックスはその見出し自身のセグメントに付き、子見出しも継承する。
- 見出しは 0-3 スペースの字下げを許す（CommonMark）。
- fenced code block は CommonMark 準拠の同種・同長以上で閉じる。
  開閉 fence 内の `#` は見出しにしない。
- closing `#` は空白区切りの場合だけ剥がす（`## C#` は "C#"）。
- セクション本文は次の見出しまで（子見出し配下は子のキーへ入る）。
  親の本文変更と子見出し追加は別セクション扱い。
"""
from __future__ import annotations

import hashlib
import re

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+[ \t]*)?$")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_PREAMBLE = "(preamble)"


def _fence_state(line: str, open_fence: tuple[str, int] | None):
    """(new_open_fence, is_fence_line) を返す。"""
    if open_fence is None:
        match = _FENCE_OPEN.match(line)
        if not match:
            return None, False
        marker = match.group(1)
        # バッククォート fence の info string にバッククォートは不可
        if marker[0] == "`" and "`" in match.group(2):
            return None, False
        return (marker[0], len(marker)), True
    close = _FENCE_CLOSE.match(line)
    if close:
        marker = close.group(1)
        if marker[0] == open_fence[0] and len(marker) >= open_fence[1]:
            return None, True
    return open_fence, True


def section_digests(text: str) -> dict[str, str]:
    """見出しパス -> 正規化セクション本文の sha256。"""
    sections: dict[str, list[str]] = {}
    counts: dict[str, int] = {}
    stack: list[tuple[int, str]] = []
    current = _PREAMBLE
    sections.setdefault(current, [])
    fence: tuple[str, int] | None = None
    for line in (text or "").splitlines():
        fence, is_fence = _fence_state(line, fence)
        if not is_fence and fence is None:
            match = _HEADING.match(line)
            if match:
                level = len(match.group(1))
                title = match.group(2).strip()
                while stack and stack[-1][0] >= level:
                    stack.pop()
                base = [t for _, t in stack]
                candidate = " > ".join(base + [title])
                count = counts.get(candidate, 0) + 1
                counts[candidate] = count
                resolved = title if count == 1 else f"{title} [#{count}]"
                stack.append((level, resolved))
                key = " > ".join(base + [resolved])
                current = key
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
