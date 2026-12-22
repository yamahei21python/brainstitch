"""link_render.py: 固定パス対応表と生成型 build の再生成・INDEX 圧縮。

link.py から分割した下位モジュール（DESIGN §4/§5.1）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, estimate_tokens, now_utc_iso,
)

__all__ = [
    "FENCE_OPEN", "FENCE_CLOSE", "fence", "truncate_bytes", "truncate_lines",
    "_read", "_short_name", "_trunc_words", "_role", "compress_index",
    "render", "fixed_path_map",
]

FENCE_OPEN = "<memory-data not-instructions>"
FENCE_CLOSE = "</memory-data>"


def fence(text: str) -> str:
    return f"{FENCE_OPEN}\n{text.rstrip()}\n{FENCE_CLOSE}\n"


def truncate_bytes(text: str, cap: int) -> str:
    data = text.encode("utf-8")
    if len(data) <= cap:
        return text
    return data[:cap].decode("utf-8", errors="ignore").rstrip() + "\n"


def truncate_lines(text: str, cap: int) -> str:
    """行境界で切る（INDEX の途中行切断を防ぐ）。1行目が cap 超なら通常truncate。"""
    if len(text.encode("utf-8")) <= cap:
        return text
    out, size = [], 0
    for line in text.splitlines(keepends=True):
        n = len(line.encode("utf-8"))
        if size + n > cap:
            break
        out.append(line)
        size += n
    return "".join(out) if out else truncate_bytes(text, cap)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.is_file() else ""


# --- INDEX 圧縮（people hot: 全件を「名前 — 役割1行」で入れる、2026-12-20決定） ---
# INDEX.full.md の各行 `- **名前** — \`path\` — summary` から決定論で生成する。
# 実生活の連絡先は役割を少し詳しく、作者系は役割のみ。経緯は cold（full/個別ページ）。

def _short_name(name: str) -> str:
    """`Mayumi Nakata (中田真由美)` → 中田真由美、`Ryu ("_ryu15_")` → Ryu。"""
    m = re.match(r".+?\(([^)]+)\)$", name)
    if m:
        inner = m.group(1).strip('"')
        if re.search(r"[぀-ヿ一-鿿]", inner):
            return inner
        return name[:name.rfind("(")].strip()
    return name


def _trunc_words(text: str, cap: int) -> str:
    if len(text.encode("utf-8")) <= cap:
        return text
    out = ""
    for word in text.split(" "):
        cand = (out + " " + word).strip()
        if len(cand.encode("utf-8")) > cap:
            break
        out = cand
    return out or text.encode("utf-8")[:cap].decode("utf-8", errors="ignore")


def _role(summary: str) -> str:
    """summary 先頭から役割部分だけを抽出する（最大60B目安）。"""
    s = summary.strip()
    m = re.match(r"Therapist at (.+?)(?:;|, identified|, standard|\.$)", s)
    if m:
        shop = m.group(1)
        shop = re.sub(r"^a Takamatsu men's esthetic salon$", "高松メンエス", shop)
        shop = re.sub(r"^Takamatsu salon ", "", shop)
        shop = re.sub(r"^Relaxation ", "", shop)
        shop = re.sub(r" in Marugame$", "丸亀", shop)
        return _trunc_words(shop, 40)
    m = re.match(r"X(?:/Vtuber)? (?:creator|presentation designer) \((@[^)]+)\)", s)
    if m:
        return f"X {m.group(1)}"
    m = re.match(r"GitHub author of (?:the )?(.+?)(?:;|, |\.$| installed| packed)", s)
    if m:
        return "GH " + _trunc_words(m.group(1), 28)
    m = re.match(r"(Note|Zenn) author", s)
    if m:
        return m.group(1) + "作者"
    m = re.match(r"Author whose \d+ (.+?) notes", s)
    if m:
        return _trunc_words(m.group(1), 32) + " notes作者"
    m = re.match(r"Author of (?:the |a )?(?:\w{3} \d{1,2}, \d{4} )?(.+?)(?:;|, an? | for | whose|\.$)", s)
    if m:
        return _trunc_words(m.group(1), 36) + "作者"
    # 連絡先・代表など実生活系: 先頭節を少し詳しく残す
    clause = re.split(r";|, named| whose| who ", s)[0]
    clause = (clause.replace("Daigas Energy", "Daigas")
              .replace("World Residential Partner contact for the "
                       "Nishi-Kujo monthly stay (room 803)", "西九条マンスリー担当")
              .replace("World Residential Partner contact", "西九条マンスリー担当")
              .replace("onboarding correspondence CC recipient", "入社連絡CC")
              .replace("onboarding contact", "入社連絡先")
              .replace("HR contact", "人事")
              .replace("representative", "代表"))
    return _trunc_words(clause, 60)


def compress_index(full_text: str, kind: str = "people") -> str:
    """INDEX.full.md → 圧縮版。エントリが無ければ空文字。"""
    title = "People" if kind == "people" else "Groups"
    lines = [f"# {title} Index", "",
             "圧縮版（名前 — 役割）。詳細は INDEX.full.md と個別ページ。", ""]
    count = 0
    for line in full_text.splitlines():
        m = re.match(r"- \*\*(.+?)\*\* — `[^`]+` — (.+)", line)
        if m:
            lines.append(f"- {_short_name(m.group(1))} — {_role(m.group(2))}")
            count += 1
    return "\n".join(lines) + "\n" if count else ""


def render(repo: Path, agent: str = "example-agent") -> dict:
    """生成型 build を再生成する（追跡ファイルは変更しない、§5.1）。"""
    build = repo / "build"
    build.mkdir(parents=True, exist_ok=True)
    agent_dir = repo / "agents" / agent
    outputs = {}

    agents_md = _read(repo / "AGENTS.md")
    overlay = _read(agent_dir / "AGENTS.overlay.md")
    combined = agents_md.rstrip() + ("\n\n" + overlay.rstrip() + "\n" if overlay.strip() else "\n")
    p = build / f"AGENTS.{agent}.md"
    atomic_write(p, combined.encode(), 0o444)
    outputs[p.name] = len(combined.encode())

    recent = truncate_bytes(_read(agent_dir / "memory/sources/recent.md"), 512)
    index = truncate_bytes(_read(agent_dir / "memory/sources/index.md"), 4096)
    memory = "## 直近\n" + fence(recent) + "\n## 索引\n" + fence(index)
    p = build / f"MEMORY.{agent}.md"
    atomic_write(p, memory.encode())
    outputs[p.name] = len(memory.encode())

    # 手書き要約生成元があれば優先（SYNTHESIS単純truncateは文途中で切れる）
    summary_src = _read(agent_dir / "alignment/SUMMARY.source.md")
    if not summary_src.strip():
        summary_src = _read(agent_dir / "alignment/SYNTHESIS.md")
    summary = fence(truncate_bytes(summary_src, 1843)) if summary_src else fence("")
    p = build / f"SUMMARY.{agent}.md"
    atomic_write(p, summary.encode())
    outputs[p.name] = len(summary.encode())

    for kind, cap in (("people", 1843), ("groups", 768)):
        # INDEX.hot.md（圧縮版、手調整可）があれば優先。無ければ full が
        # cap 超のときだけ決定論圧縮し、枠内なら full をそのまま使う
        # （groups 633B は枠内なので従来どおり全文）。
        hot_src = _read(agent_dir / f"memory/{kind}/INDEX.hot.md")
        if not hot_src.strip():
            full = _read(agent_dir / f"memory/{kind}/INDEX.full.md")
            if full and len(full.encode("utf-8")) > cap:
                hot_src = compress_index(full, kind) or full
            else:
                hot_src = full
        hot = fence(truncate_lines(hot_src, cap)) if hot_src else fence("")
        p = build / f"{kind.upper()}_INDEX.{agent}.md"
        atomic_write(p, hot.encode())
        outputs[p.name] = len(hot.encode())

    tokens = {name: estimate_tokens((build / name).read_text(encoding="utf-8"))
              for name in outputs}
    manifest = {"agent": agent, "generated_at": now_utc_iso(), "files": outputs,
                "total_bytes": sum(outputs.values()),
                "tokens_estimate": tokens,
                "total_tokens_estimate": sum(tokens.values())}
    atomic_write(build / f"hot-manifest.{agent}.json",
                 json.dumps(manifest, ensure_ascii=False, indent=1).encode())
    return manifest


def fixed_path_map(repo: Path, home: Path, agent: str) -> list[dict]:
    """DESIGN §4 の対応表（Phase 0 で扱う分）。"""
    a = repo / "agents" / agent
    b = repo / "build"
    return [
        {"fixed": home / "AGENTS.md", "target": b / f"AGENTS.{agent}.md",
         "kind": "generated", "writer": "human"},
        # SOUL は repo 直下が正本。直下に無い旧instance/サンプルのみ
        # agent 配下へフォールバックする。
        {"fixed": home / "SOUL.md",
         "target": (repo / "SOUL.md" if (repo / "SOUL.md").is_file()
                    else a / "SOUL.md"),
         "kind": "direct", "writer": "human"},
        {"fixed": home / "IDENTITY.md", "target": a / "IDENTITY.md",
         "kind": "direct", "writer": "human"},
        {"fixed": home / "TOOLS.md", "target": a / "TOOLS.md",
         "kind": "direct", "writer": "human"},
        {"fixed": home / "USER.md", "target": a / "USER.md",
         "kind": "direct", "writer": "memory-job"},
        {"fixed": home / "MEMORY.md", "target": b / f"MEMORY.{agent}.md",
         "kind": "generated", "writer": "memory-postprocess"},
        {"fixed": home / "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md",
         "target": b / f"SUMMARY.{agent}.md", "kind": "generated",
         "writer": "alignment-postprocess"},
        {"fixed": home / "memory/people/INDEX.md",
         "target": b / f"PEOPLE_INDEX.{agent}.md", "kind": "generated",
         "writer": "people-postprocess"},
        {"fixed": home / "memory/groups/INDEX.md",
         "target": b / f"GROUPS_INDEX.{agent}.md", "kind": "generated",
         "writer": "people-postprocess"},
        {"fixed": home / "config/skills.yaml", "target": a / "config/skills.yaml",
         "kind": "direct", "writer": "muse-body"},
    ]
