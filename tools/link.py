"""link.py: render / link / heal / verify / bootstrap（DESIGN §4/§5.1/§5.2）。

固定パスは --home で差し替え可能（テスト・dry-run 用）。
実固定パスへの切替は Phase 1/2 の仕事で、ここでは明示実行時のみ行う。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, default_state_dir, estimate_tokens, evacuate, load_yaml,
    now_utc_iso, repo_lock, sha256_bytes, sha256_file,
)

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
        {"fixed": home / "SOUL.md", "target": a / "SOUL.md",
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


# --- content-sync（コアファイルは symlink 不可のため内容同期、2026-12-20実測） ---
# AGENTS/SOUL/IDENTITY/TOOLS/USER/MEMORY は runtime が削除・rename を禁止し
# symlink 化できない。repo 生成物を固定パスへ in-place 上書き書込して同期する
# （atomic rename も禁止対象のため atomic_write は使わない）。
# people/groups INDEX は symlink 可能で従来 heal のまま。

# 固定パス（home相対）→ modes.yaml sync キー
SYNC_KEYS = {
    "AGENTS.md": "agents_md",
    "SOUL.md": "soul_md",
    "IDENTITY.md": "identity_md",
    "TOOLS.md": "tools_md",
    "USER.md": "user_md",
    "MEMORY.md": "memory_index",
    "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md": "alignment_summary",
    "memory/people/INDEX.md": "people_index",
    "memory/groups/INDEX.md": "groups_index",
    "config/skills.yaml": "skills_yaml",
}

# modes.yaml に記載が無い場合の既定（安全側: 未切替は off）
_SYNC_DEFAULTS = {
    "people_index": ("symlink", True),
    "groups_index": ("symlink", True),
    "user_md": ("content-sync", True),
    "tools_md": ("content-sync", True),
    "soul_md": ("content-sync", True),
    "identity_md": ("content-sync", True),
    "agents_md": ("content-sync", False),
    "memory_index": ("content-sync", False),
    "alignment_summary": ("content-sync", False),
    "skills_yaml": ("content-sync", False),
}


def load_sync_modes(repo: Path, agent: str) -> dict:
    """config/modes.yaml の sync.<agent> を {key: {method, enabled}} で返す。"""
    out = {k: {"method": m, "enabled": e} for k, (m, e) in _SYNC_DEFAULTS.items()}
    path = repo / "config" / "modes.yaml"
    if path.is_file():
        try:
            data = load_yaml(path) or {}
        except Exception:
            data = {}
        for key, val in ((data.get("sync") or {}).get(agent) or {}).items():
            if isinstance(val, dict):
                cur = out.get(key, {"method": "content-sync", "enabled": False})
                out[key] = {"method": val.get("method", cur["method"]),
                            "enabled": bool(val.get("enabled", cur["enabled"]))}
    return out


def _sync_key(home: Path, fixed: Path) -> str | None:
    try:
        rel = fixed.resolve().relative_to(home.resolve()).as_posix() \
            if not fixed.is_symlink() else None
    except ValueError:
        rel = None
    if rel is None:
        # symlink / home外: 文字列末尾で判定
        s = str(fixed)
        for r, k in SYNC_KEYS.items():
            if s.endswith("/" + r):
                return k
        return None
    return SYNC_KEYS.get(rel)


def _content_source(repo: Path, agent: str, entry: dict, key: str) -> Path:
    """content-sync の同期元。USER は root 共通版が正本。"""
    if key == "user_md":
        return repo / "USER.md"
    return entry["target"]


def _write_in_place(path: Path, data: bytes) -> None:
    """rename を使わず上書き書込（コアファイルの rename 禁止対策）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _save_state(state_dir: Path, paths: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(state_dir / "muse-sync.json",
                 json.dumps({"version": 2, "paths": paths}, indent=1).encode(),
                 0o600)


def _existing_evacuation(backup_root: Path, name: str,
                         sha: str | None) -> Path | None:
    """同名・同hash の退避コピーが既にあればそのパス（重複作成抑止）。"""
    if not sha:
        return None
    ingest = backup_root / "ingest"
    if not ingest.is_dir():
        return None
    for cand in sorted(ingest.glob(f"*/{name}")):
        if cand.is_file() and sha256_file(cand) == sha:
            return cand
    return None


def _content_sync_entry(repo, home, agent, entry, key, state, backup_root,
                        dry_run, enabled) -> dict:
    fixed = entry["fixed"]
    source = _content_source(repo, agent, entry, key)
    row = {**_label(entry), "target": str(source), "key": key,
           "method": "content-sync", "enabled": enabled}
    try:
        return _content_sync_entry_inner(repo, home, agent, entry, key,
                                         state, backup_root, dry_run,
                                         enabled, row, fixed, source)
    except PermissionError as e:
        # runtime 保護パス等で書けない場合は当該エントリだけ skip し、
        # 他エントリの同期を落とさない
        return {**row, "action": "skip-protected", "error": str(e)}


def _content_sync_entry_inner(repo, home, agent, entry, key, state,
                              backup_root, dry_run, enabled, row, fixed,
                              source) -> dict:
    if not enabled:
        return {**row, "action": "skip-disabled"}
    if fixed.is_symlink():
        return {**row, "action": "skip-symlink (heal対象)"}
    if not source.is_file():
        return {**row, "action": "skip-no-source"}
    src_bytes = source.read_bytes()
    src_sha = sha256_bytes(src_bytes)
    fixed_sha = sha256_file(fixed)
    row.update({"source_sha": src_sha, "fixed_sha": fixed_sha})
    if fixed_sha == src_sha:
        if not dry_run:
            state[str(fixed)] = {"type": "file", "last_sha": src_sha,
                                 "method": "content-sync",
                                 "synced_at": now_utc_iso()}
        return {**row, "action": "ok"}
    last_sha = (state.get(str(fixed)) or {}).get("last_sha")
    # 前回同期以降に固定パス側が変更された / 初回で内容が違う:
    # 上書きで消さず ingest 候補として退避してから同期する
    local_changed = fixed_sha is not None and fixed_sha != last_sha
    if dry_run:
        return {**row, "action": "would-evacuate+sync" if local_changed
                else "would-sync"}
    evacuated = None
    if local_changed:
        # 同hash退避済みなら再作成しない（書込失敗時の毎回退避を防ぐ）
        existing = _existing_evacuation(backup_root, fixed.name, fixed_sha)
        evacuated = str(existing) if existing else str(
            evacuate(fixed, backup_root, "ingest", rel=fixed.name))
    _write_in_place(fixed, src_bytes)
    state[str(fixed)] = {"type": "file", "last_sha": src_sha,
                         "method": "content-sync", "synced_at": now_utc_iso()}
    return {**row, "action": "evacuated+synced" if evacuated else "synced",
            "evacuated": evacuated}


def content_sync(repo: Path, home: Path, agent: str,
                 state_dir: Path | None = None,
                 backup_root: Path | None = None, dry_run: bool = False,
                 only=None, enable=None) -> list[dict]:
    """content-sync 対象パスを repo 生成物で上書き同期する。

    有効化は modes.yaml の enabled が既定。enable（キー名 / パス末尾 / "all"）
    指定時のみ未切替パス（AGENTS/MEMORY/alignment 等）も書込む。
    """
    state_dir = state_dir or default_state_dir()
    backup_root = backup_root or (Path.home() / "backups")
    modes = load_sync_modes(repo, agent)
    enable = list(enable or [])
    results = []
    with repo_lock(state_dir / "muse-repo.lock") as locked:
        if locked is None:
            return [{"action": "skip-locked"}]
        if not dry_run:
            render(repo, agent)
        state = _load_state(state_dir)
        for entry in fixed_path_map(repo, home, agent):
            fixed = entry["fixed"]
            key = _sync_key(home, fixed)
            mode = modes.get(key or "", {"method": "symlink", "enabled": False})
            if mode["method"] != "content-sync":
                continue
            if only and not _only_match(fixed, only):
                results.append({**_label(entry), "key": key,
                                "method": "content-sync",
                                "action": "skip-not-selected"})
                continue
            enabled = mode["enabled"] or "all" in enable or key in enable \
                or _only_match(fixed, enable)
            results.append(_content_sync_entry(
                repo, home, agent, entry, key, state, backup_root,
                dry_run, enabled))
        if not dry_run:
            _save_state(state_dir, state)
    return results


def _relink(fixed: Path, target: Path) -> None:
    fixed.parent.mkdir(parents=True, exist_ok=True)
    if fixed.is_symlink() or fixed.exists():
        fixed.unlink()
    fixed.symlink_to(target)


def link(repo: Path, home: Path, agent: str, dry_run: bool = False) -> list[dict]:
    """symlink 作成・修正。実ファイルは上書きせず heal/bootstrap へ回す。"""
    results = []
    for entry in fixed_path_map(repo, home, agent):
        fixed, target = entry["fixed"], entry["target"]
        if fixed.is_symlink() and os.readlink(fixed) == str(target):
            results.append({**_label(entry), "action": "ok"})
        elif fixed.exists() and not fixed.is_symlink():
            results.append({**_label(entry), "action": "skip-real-file (heal/bootstrap)"})
        else:
            if not dry_run:
                _relink(fixed, target)
            results.append({**_label(entry), "action": "linked"})
    return results


def _label(entry):
    return {"fixed": str(entry["fixed"]), "target": str(entry["target"]),
            "kind": entry["kind"], "writer": entry["writer"]}


def heal_decision(fixed: Path, target: Path, writer: str,
                  base_sha: str | None, head_sha: str | None) -> str:
    """direct ファイルの3方向判定（DESIGN §5.2）。判定文字列を返す純関数。"""
    if fixed.is_symlink():
        if os.readlink(fixed) != str(target):
            return "relink-other-target"
        return "ok" if sha256_file(target) == head_sha else "uncommitted-change"
    if not fixed.exists():
        if head_sha is None:
            return "noop-deleted"
        if sha256_file(target) == head_sha:
            return "local-deleted-writer" if writer != "human" else "local-deleted-human"
        return "conflict-both-changed"
    # 実ファイル化
    if base_sha is None:
        return "bootstrap-required"
    local_sha = sha256_file(fixed)
    repo_sha = sha256_file(target)
    if local_sha == repo_sha:
        return "relink-same-content"
    if repo_sha == head_sha:
        return "ingest-local" if writer != "human" else "evacuate-relink-human"
    return "conflict-both-changed"


def git_head_sha256(repo: Path, target: Path) -> str | None:
    """git HEAD の blob 内容の sha256。repo外・未commit・git無しは None。"""
    try:
        rel = target.resolve().relative_to(repo.resolve())
    except ValueError:
        return None
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"HEAD:{rel.as_posix()}"],
        capture_output=True)
    if proc.returncode != 0:
        return None
    return sha256_bytes(proc.stdout)


def _only_match(fixed: Path, only) -> bool:
    """--only 指定との一致（絶対パス / home相対 / 末尾一致）。"""
    s = str(fixed)
    return any(s == o or s.endswith("/" + o.strip("/")) for o in only)


def heal(repo: Path, home: Path, agent: str, state_dir: Path | None = None,
         backup_root: Path | None = None, dry_run: bool = False,
         only=None, enable=None) -> list[dict]:
    """heal 実行（排他ロック内、journal 付き）。衝突は停止し部分適用しない。

    対象は切替済みパス（symlink、または state に基準値登録済み）のみ。
    未切替の実ファイルは触らず skip として報告する（カナリア切替対応）。
    only 指定時はそのパスだけを対象にする（未切替でも明示指定が優先）。
    """
    state_dir = state_dir or default_state_dir()
    backup_root = backup_root or (Path.home() / "backups")
    journal_path = state_dir / "muse-heal-journal.json"
    results = []
    with repo_lock(state_dir / "muse-repo.lock") as locked:
        if locked is None:
            return [{"action": "skip-locked"}]
        if not dry_run:
            atomic_write(journal_path, json.dumps(
                {"started_at": now_utc_iso(), "agent": agent}).encode(), 0o600)
        state = _load_state(state_dir)
        modes = load_sync_modes(repo, agent)
        enable = list(enable or [])
        for entry in fixed_path_map(repo, home, agent):
            fixed, target = entry["fixed"], entry["target"]
            key = _sync_key(home, fixed)
            mode = modes.get(key or "", {"method": "symlink", "enabled": False})
            if only and not _only_match(fixed, only):
                results.append({**_label(entry), "action": "skip-not-selected"})
                continue
            # bootstrap で symlink 切替済み（state登録あり・method未記録）は
            # 従来 heal を優先。content-sync へは明示実行で移行する
            legacy_switched = str(fixed) in state and \
                (state.get(str(fixed)) or {}).get("method") != "content-sync"
            if mode["method"] == "content-sync" and not fixed.is_symlink() \
                    and not legacy_switched:
                # コアファイル: symlink ではなく内容同期（有効化時のみ書込）
                enabled = mode["enabled"] or "all" in enable or key in enable \
                    or _only_match(fixed, enable)
                if not enabled:
                    results.append({**_label(entry),
                                    "action": "skip-unswitched-real-file"})
                    continue
                if not dry_run and entry["kind"] == "generated":
                    render(repo, agent)
                results.append(_content_sync_entry(
                    repo, home, agent, entry, key, state, backup_root,
                    dry_run, enabled))
                continue
            switched = fixed.is_symlink() or str(fixed) in state
            if not only and not switched:
                results.append({**_label(entry),
                                "action": "skip-unswitched-real-file"})
                continue
            base = (state.get(str(fixed)) or {}).get("last_sha")
            # 現在ファイルhashを渡すと symlink 経由編集が常に ok になる。
            # git HEAD blob と比較し、git 無し/未commit は bootstrap 基準値へ。
            head = git_head_sha256(repo, target) or base
            if entry["kind"] == "generated":
                action = _heal_generated(repo, agent, entry, backup_root, dry_run)
            else:
                action = heal_decision(fixed, target, entry["writer"], base, head)
                if not dry_run:
                    action = _apply_heal(entry, action, backup_root)
            results.append({**_label(entry), "action": action})
            if action.startswith("conflict") or action == "bootstrap-required":
                results.append({"action": "stop-partial-apply-aborted"})
                break
        if not dry_run:
            _save_state(state_dir, state)
            atomic_write(journal_path, json.dumps(
                {"started_at": None, "finished_at": now_utc_iso(),
                 "results": len(results)}).encode(), 0o600)
    return results


def _apply_heal(entry, action, backup_root) -> str:
    fixed, target = entry["fixed"], entry["target"]
    if action in ("ok", "uncommitted-change", "noop-deleted"):
        return action
    if action.startswith("conflict") or action == "bootstrap-required":
        if fixed.exists() and not fixed.is_symlink():
            evacuate(fixed, backup_root, "heal")
        return action
    if fixed.exists() and not fixed.is_symlink():
        evacuate(fixed, backup_root, "heal")
        if action == "ingest-local":
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(target, fixed.read_bytes())
    _relink(fixed, target)
    return action


def _heal_generated(repo, agent, entry, backup_root, dry_run) -> str:
    fixed, target = entry["fixed"], entry["target"]
    if fixed.is_symlink() and os.readlink(fixed) == str(target):
        return "ok"
    if dry_run:
        return "regenerate-relink"
    if fixed.exists() and not fixed.is_symlink():
        # job 出力の可能性: ingest 退避してから build 再生成（§5.2）
        evacuate(fixed, backup_root, "ingest")
    render(repo, agent)
    _relink(fixed, target)
    return "regenerated-relinked"


def _load_state(state_dir: Path) -> dict:
    path = state_dir / "muse-sync.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data.get("paths", {}) if data.get("version", 0) >= 2 else {}
        except Exception:
            return {}
    return {}


def bootstrap(repo: Path, home: Path, agent: str, choose: str | None = None,
              state_dir: Path | None = None) -> dict:
    """初回基準値作成。自動上書きしない（§5.1）。--choose 明示後のみ symlink。"""
    state_dir = state_dir or default_state_dir()
    report = []
    for entry in fixed_path_map(repo, home, agent):
        fixed, target = entry["fixed"], entry["target"]
        report.append({**_label(entry),
                       "fixed_sha": sha256_file(fixed) if not fixed.is_symlink() else None,
                       "target_sha": sha256_file(target),
                       "fixed_is_symlink": fixed.is_symlink()})
    if choose is None:
        return {"action": "report-only (自動変更しない)", "report": report}
    if choose not in ("repo", "local"):
        raise ValueError("--choose must be repo|local")
    render(repo, agent)
    paths = {}
    for entry in fixed_path_map(repo, home, agent):
        fixed, target = entry["fixed"], entry["target"]
        if choose == "local" and fixed.is_file() and not fixed.is_symlink() \
                and entry["kind"] == "direct":
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(target, fixed.read_bytes())
        _relink(fixed, target)
        paths[str(fixed)] = {"type": "file", "last_sha": sha256_file(target)}
    atomic_write(state_dir / "muse-sync.json",
                 json.dumps({"version": 2, "paths": paths}, indent=1).encode(), 0o600)
    return {"action": f"bootstrapped choose={choose}", "report": report}


def verify(repo: Path, home: Path, agent: str) -> list[dict]:
    modes = load_sync_modes(repo, agent)
    results = []
    for entry in fixed_path_map(repo, home, agent):
        fixed, target = entry["fixed"], entry["target"]
        key = _sync_key(home, fixed)
        mode = modes.get(key or "", {"method": "symlink", "enabled": False})
        if mode["method"] == "content-sync" and not fixed.is_symlink():
            source = _content_source(repo, agent, entry, key)
            ok = fixed.is_file() and source.is_file() and \
                sha256_file(fixed) == sha256_file(source)
            results.append({**_label(entry), "target": str(source),
                            "key": key, "method": "content-sync",
                            "enabled": mode["enabled"], "ok": ok,
                            "state": "real-file" if fixed.exists() else "missing"})
            continue
        ok = fixed.is_symlink() and os.readlink(fixed) == str(target)
        results.append({**_label(entry), "key": key, "method": "symlink",
                        "ok": ok,
                        "state": "symlink" if fixed.is_symlink()
                        else "real-file" if fixed.exists() else "missing"})
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="link/render/heal/bootstrap/verify")
    ap.add_argument("command", choices=["render", "link", "heal", "verify", "bootstrap",
                                        "compress-index", "content-sync"])
    ap.add_argument("--kind", choices=["people", "groups"], default="people",
                    help="compress-index 対象")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--agent", default="example-agent")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--choose", choices=["repo", "local"])
    ap.add_argument("--only", action="append", default=[],
                    help="heal/content-sync 対象パス（複数可、末尾一致）")
    ap.add_argument("--enable", action="append", default=[],
                    help="content-sync 有効化（キー名/パス末尾/all、複数可）。"
                         "未切替パスはこれが無いと書込まない")
    args = ap.parse_args(argv)
    repo, home = Path(args.repo).resolve(), Path(args.home).expanduser().resolve()
    if args.command == "compress-index":
        # INDEX.full.md → INDEX.hot.md を生成（full 更新時に再実行する）
        src = repo / "agents" / args.agent / "memory" / args.kind / "INDEX.full.md"
        dst = src.with_name("INDEX.hot.md")
        text = compress_index(_read(src), args.kind)
        if not text:
            print(json.dumps({"error": f"no entries in {src}"}, ensure_ascii=False))
            return 1
        if not args.dry_run:
            atomic_write(dst, text.encode())
        print(json.dumps({"written": str(dst), "bytes": len(text.encode()),
                          "entries": text.count("\n- ")}, ensure_ascii=False))
    elif args.command == "render":
        print(json.dumps(render(repo, args.agent), ensure_ascii=False))
    elif args.command == "link":
        print(json.dumps(link(repo, home, args.agent, args.dry_run),
                         ensure_ascii=False, indent=1))
    elif args.command == "heal":
        print(json.dumps(heal(repo, home, args.agent, dry_run=args.dry_run,
                              only=args.only or None, enable=args.enable),
                         ensure_ascii=False, indent=1))
    elif args.command == "content-sync":
        print(json.dumps(content_sync(repo, home, args.agent,
                                      dry_run=args.dry_run,
                                      only=args.only or None,
                                      enable=args.enable),
                         ensure_ascii=False, indent=1))
    elif args.command == "verify":
        rows = verify(repo, home, args.agent)
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0 if all(r["ok"] for r in rows) else 1
    else:
        print(json.dumps(bootstrap(repo, home, args.agent, args.choose),
                         ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
