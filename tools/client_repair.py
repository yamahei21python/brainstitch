"""muse-brain thin client の下位モジュール: 安全な自動修復。

対象は配布スクリプト配置と symlink 張り直し・content-sync（copy）のみ:
  - 通常ファイルの上書き・削除はしない
  - 配置元（deploy clone）の hash が desired と一致する場合だけ配置する
  - 配置は一時ファイル経由の原子的な置換
repair --apply は client.lock で同時実行を排他する。
"""

from __future__ import annotations

import fcntl
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from client_core import ClientError, Config, _safe_join, sha256_file  # noqa: E402
from ingest_keys import (  # noqa: E402
    SHRINK_GUARD_MIN_BYTES, SHRINK_GUARD_RATIO, is_ingest_home_key,
)

__all__ = [
    "RepairAction", "plan_repairs", "client_lock_path", "client_lock",
    "apply_repairs", "_same_file", "_overwrite_inplace", "_install_file",
    "_backup_file",
]

@dataclass
class RepairAction:
    kind: str          # install_script / install_hook_script / relink_core_file
    target: str        # desired 上の path / id / key
    source: str        # 配置元パス
    destination: str   # 配置先パス
    applicable: bool
    note: str = ""

    def to_dict(self) -> dict:
        return {"kind": self.kind, "target": self.target, "source": self.source,
                "destination": self.destination, "applicable": self.applicable,
                "note": self.note}


def plan_repairs(cfg: Config, desired: dict, drifts: list[dict]) -> list[RepairAction]:
    actions: list[RepairAction] = []
    # home_ahead は home が正本より新しい正常状態。drifts に混在して渡されても
    # 上書き対象にしない（hash 一致まで ingest 待ち）。
    drift_keys = {(d["kind"], d["target"]) for d in drifts
                  if d.get("reason") != "home_ahead"}

    for script in desired["scripts"]:
        if ("script", script["path"]) not in drift_keys:
            continue
        source = _safe_join(cfg.deploy_repo, script["path"])
        if cfg.scripts_dir is None:
            actions.append(RepairAction(
                "install_script", script["path"], str(source), str(source), False,
                "scripts_dir 未設定: repo 内ファイルの乖離は git 更新側の担当"))
            continue
        destination = _safe_join(cfg.scripts_dir, script["path"])
        if source is None or destination is None:
            actions.append(RepairAction("install_script", script["path"],
                                        str(source), str(destination), False,
                                        "unsafe path"))
        elif sha256_file(source) != script["sha256"]:
            actions.append(RepairAction("install_script", script["path"],
                                        str(source), str(destination), False,
                                        "配置元 hash が desired と不一致（repo 未更新）"))
        else:
            actions.append(RepairAction("install_script", script["path"],
                                        str(source), str(destination), True))

    for hook in desired["hooks"]:
        if ("hook", hook["id"]) not in drift_keys:
            continue
        source = cfg.deploy_repo / "tools-dist" / "hooks" / f"{hook['id']}.sh"
        if cfg.hooks_dir is None:
            continue  # 配置先不明。登録系の乖離はアダプタ層の担当
        destination = cfg.hooks_dir / f"{hook['id']}.sh"
        if destination.resolve() == source.resolve():
            continue
        if sha256_file(source) != hook["script_sha256"]:
            actions.append(RepairAction("install_hook_script", hook["id"],
                                        str(source), str(destination), False,
                                        "配置元 hash が desired と不一致（repo 未更新）"))
        else:
            actions.append(RepairAction("install_hook_script", hook["id"],
                                        str(source), str(destination), True))

    for core in desired["core_files"]:
        if ("core_file", core["key"]) not in drift_keys:
            continue
        destination = _safe_join(cfg.home, core["key"])
        source_rel = core.get("source") or core["key"]
        source = _safe_join(cfg.deploy_repo, source_rel)
        if destination is None or source is None:
            actions.append(RepairAction("relink_core_file", core["key"],
                                        str(source), str(destination), False,
                                        "unsafe path"))
            continue
        if core["method"] == "symlink":
            if not source.exists():
                actions.append(RepairAction(
                    "relink_core_file", core["key"], str(source),
                    str(destination), False, "配置元が存在しない"))
            elif destination.exists() and not destination.is_symlink():
                actions.append(RepairAction(
                    "relink_core_file", core["key"], str(source),
                    str(destination), False,
                    "通常ファイルが存在する（上書きしない）"))
            elif sha256_file(source) != core["sha256"]:
                actions.append(RepairAction(
                    "relink_core_file", core["key"], str(source),
                    str(destination), False,
                    "配置元 hash が desired と不一致（repo 未更新）"))
            else:
                actions.append(RepairAction(
                    "relink_core_file", core["key"], str(source),
                    str(destination), True))
        elif core["method"] == "copy":
            # content-sync 相当: 生成元 hash が desired と一致する場合のみ
            # in-place 上書きする（runtime が rename を禁止するため rename しない）。
            if core.get("enabled") is False:
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), False,
                    "modes.yaml で content-sync 無効（enabled: false）"))
                continue
            if not source.exists():
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), False, "生成元が存在しない"))
            elif sha256_file(source) != core["sha256"]:
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), False,
                    "配置元 hash が desired と不一致（repo 未更新）"))
            elif destination.is_symlink():
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), False,
                    "配置先が symlink（symlink 方式の担当）"))
            elif destination.exists() and destination.is_dir():
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), False, "配置先がディレクトリ"))
            elif destination.exists() and _same_file(source, destination):
                continue
            elif (is_ingest_home_key(core["key"])
                  and destination.exists()
                  and destination.stat().st_size >= SHRINK_GUARD_MIN_BYTES
                  and source.stat().st_size
                  < destination.stat().st_size * SHRINK_GUARD_RATIO):
                # shrink guard: 痩せた生成物で home を消さない
                # （link_sync.content_sync と同じ対象・閾値。2026-12-25
                # alignment_summary / skills_yaml 全agent enabled 化に
                # 合わせて対象を揃えた）。
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), False,
                    "shrink guard: 生成元が home の50%未満"))
            else:
                actions.append(RepairAction(
                    "sync_core_file", core["key"], str(source),
                    str(destination), True,
                    "content-sync 上書き（事前に desired hash と照合済み）"))
        # hot の自動上書きは対象外
    return actions


def _same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _overwrite_inplace(source: Path, destination: Path) -> None:
    """content-sync 相当の in-place 上書き（rename を使わない・fsync）。"""
    data = source.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and _same_file(source, destination):
        return
    with destination.open("wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        shutil.copymode(source, destination)
    except OSError:
        pass


def _install_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(destination.parent),
                                    prefix=".client-install-")
    os.close(fd)
    try:
        shutil.copyfile(source, tmp_name)
        shutil.copymode(source, tmp_name)
        os.replace(tmp_name, destination)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def client_lock_path(cfg: Config) -> Path:
    base = cfg.cache_dir if cfg.cache_dir is not None \
        else cfg.home / ".cache" / "muse-brain"
    return base / "client.lock"


@contextmanager
def client_lock(cfg: Config):
    """repair --apply の同時実行を防ぐ排他ロック（nonblocking）。"""
    path = client_lock_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fh = open(path, "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ClientError(f"client lock held: {path}") from exc
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        fh.close()


def _backup_file(destination: Path, backup_dir: Path,
                 stamp: str) -> Path:
    rel = Path(str(destination).lstrip("/"))
    target = backup_dir / rel.parent / f"{rel.name}.{stamp}.bak"
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    shutil.copy2(destination, target)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def apply_repairs(actions: list[RepairAction],
                  backup_dir: Path | None = None,
                  stamp: str | None = None) -> list[dict]:
    results = []
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for action in actions:
        if not action.applicable:
            results.append({**action.to_dict(), "applied": False})
            continue
        source, destination = Path(action.source), Path(action.destination)
        backup = None
        if backup_dir is not None and destination.exists() \
                and not destination.is_symlink() and action.kind != "relink_core_file":
            try:
                backup = str(_backup_file(destination, backup_dir, stamp))
            except OSError as exc:
                results.append({**action.to_dict(), "applied": False,
                                "error": f"backup failed: {exc}"})
                continue
        if action.kind == "relink_core_file":
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.is_symlink():
                destination.unlink()
            destination.symlink_to(source)
        elif action.kind == "sync_core_file":
            _overwrite_inplace(source, destination)
        else:
            _install_file(source, destination)
        entry = {**action.to_dict(), "applied": True}
        if backup is not None:
            entry["backup"] = backup
        results.append(entry)
    return results
