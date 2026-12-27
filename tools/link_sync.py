"""link_sync.py: symlink / content-sync / heal / bootstrap / verify。

link.py から分割した下位モジュール（DESIGN §4/§5.2）。
固定パスは --home で差し替え可能（テスト・dry-run 用）。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import (  # noqa: E402
    atomic_write, default_state_dir, evacuate, load_yaml, now_utc_iso,
    repo_lock, sha256_bytes, sha256_file,
)
from link_render import fixed_path_map, render  # noqa: E402
from ingest_keys import (  # noqa: E402
    INGEST_HOME_KEY, INGEST_SYNC_KEYS, SHRINK_GUARD_MIN_BYTES,
    SHRINK_GUARD_RATIO,
)

__all__ = [
    "SYNC_KEYS", "_SYNC_DEFAULTS", "load_sync_modes", "_sync_key",
    "_content_source", "_write_in_place", "_save_state",
    "_existing_evacuation", "_content_sync_entry", "_content_sync_entry_inner",
    "content_sync", "_relink", "link", "_label", "heal_decision",
    "git_head_sha256", "_only_match", "heal", "_apply_heal",
    "_heal_generated", "_load_state", "bootstrap", "verify",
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
    "memory/people/INDEX.md": "people_index",
    "memory/groups/INDEX.md": "groups_index",
}
# ingest 対象3キーの固定パス→syncキーは ingest_keys.py を単一正本にする。
for _ingest_sync_key, _home_rel in INGEST_HOME_KEY.items():
    SYNC_KEYS[_home_rel] = _ingest_sync_key

# modes.yaml に記載が無い場合の既定（安全側: 未切替は off）
_SYNC_DEFAULTS = {
    "people_index": ("symlink", True),
    "groups_index": ("symlink", True),
    "user_md": ("content-sync", True),
    "tools_md": ("content-sync", True),
    "soul_md": ("content-sync", True),
    "identity_md": ("content-sync", True),
    "agents_md": ("content-sync", False),
}
for _ingest_sync_key in INGEST_SYNC_KEYS:
    _SYNC_DEFAULTS[_ingest_sync_key] = ("content-sync", False)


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
    """content-sync の同期元。USER/SOUL は root 共通版が正本。"""
    if key == "user_md":
        return repo / "USER.md"
    if key == "soul_md" and (repo / "SOUL.md").is_file():
        return repo / "SOUL.md"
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
    # shrink guard: 生成元が home の半分未満なら書かない。
    # render の枠不足等で痩せた生成物が home の直近を消す経路を止める
    # （archive 側の guard は postprocess.ingest 参照）。
    # 2026-12-25 本人指示で alignment_summary / skills_yaml も全agent
    # enabled 化したため対象へ追加: alignment は要約生成物が home 全文
    # より大幅に小さい、skills_yaml は雛形（空entries）の agent があり、
    # 有効化直後の上書きで home を消す経路を止める。
    if key in INGEST_SYNC_KEYS and fixed.is_file():
        fixed_size = fixed.stat().st_size
        if fixed_size >= SHRINK_GUARD_MIN_BYTES \
                and len(src_bytes) < fixed_size * SHRINK_GUARD_RATIO:
            row.update({"source_bytes": len(src_bytes),
                        "fixed_bytes": fixed_size})
            return {**row, "action": "skip-shrink-guard"}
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
            # generated かつ symlink 方式の固定パス（people/groups INDEX）は
            # 実ファイル化していても正規の生成物なので heal 対象にする
            # （_heal_generated が ingest 退避 → render → relink する）。
            generated_symlink = (entry["kind"] == "generated"
                                 and mode["method"] == "symlink")
            switched = (fixed.is_symlink() or str(fixed) in state
                        or generated_symlink)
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
