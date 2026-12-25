#!/usr/bin/env python3
"""配布スクリプト同期＋hook登録整合チェック（同期自動化、2026-12-25）。

tools-dist/hooks/ の配布スクリプト（agent_env_loader.sh / muse-brain-*.sh /
snapshot.py）と配置先（既定 ~/hooks/scripts/）を sha256 照合し、差分が
あれば旧版を state/backup/<timestamp>/ へ退避してから原子的に配置し直す
（同一ディレクトリ tmp → os.replace。実行中スクリプトの自己置換でも
旧 inode を読む実行中プロセスには影響せず、次回実行から新版が効く）。

あわせて config/hooks.yaml（正本）と
tools-dist/hooks/registration.template.json（生成物）の整合
（hook id 集合・poll・register 既定・script 実在）をチェックする。
runtime 側の実登録はシェルから読めないため、ここでは正本と生成物の
乖離検知までを行い、結果を JSON で返す。差分時の wake 判断は呼出側
（muse-brain-heal.sh）が行う。

正本が壊れている（source ディレクトリ不在・対象0件・空ファイル）場合は
配置物を一切触らず errors に入れて exit 1。差分なしは synced 空で exit 0。
登録乖離がある場合も exit 1（配置同期自体は実施する）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

DIST_REL = Path("tools-dist") / "hooks"
HOOKS_YAML_REL = Path("config") / "hooks.yaml"
REGISTRATION_REL = DIST_REL / "registration.template.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def dist_scripts(src_dir: Path) -> list[Path]:
    """配布対象（正本）: agent_env_loader.sh / muse-brain-*.sh / snapshot.py。

    verify_adoption / provision_agent も同じ関数を使う（スコープの唯一正本）。
    """
    if not src_dir.is_dir():
        return []
    out = []
    for p in sorted(src_dir.iterdir()):
        if not p.is_file():
            continue
        if p.name in ("agent_env_loader.sh", "snapshot.py") or (
                p.name.startswith("muse-brain-") and p.suffix == ".sh"):
            out.append(p)
    return out


def sync_scripts(src_dir: Path, dest_dir: Path, state_dir: Path,
                 now: datetime | None = None) -> dict:
    """差分配置。戻り値 dict: synced/unchanged/backup/errors。"""
    result: dict = {"synced": [], "unchanged": 0, "backup": None,
                    "errors": []}
    scripts = dist_scripts(src_dir)
    if not scripts:
        result["errors"].append(
            f"配布スクリプトが見つからない（正本異常）: {src_dir}")
        return result
    # 正本の事前検証: 1つでも壊れていれば配置物を一切触らない。
    for src in scripts:
        if src.stat().st_size == 0:
            result["errors"].append(f"正本が空ファイル: {src.name}")
    if result["errors"]:
        return result

    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    backup_dir: Path | None = None
    for src in scripts:
        dest = dest_dir / src.name
        src_hash = _sha256(src)
        if dest.is_file() and _sha256(dest) == src_hash:
            result["unchanged"] += 1
            continue
        # 旧版退避（初回配置で旧版が無い場合は退避なし）
        if dest.is_file():
            if backup_dir is None:
                backup_dir = state_dir / "backup" / stamp
                backup_dir.mkdir(parents=True, exist_ok=True)
                result["backup"] = str(backup_dir)
            shutil.copy2(dest, backup_dir / src.name)
        # 原子配置: 同一ディレクトリ tmp に書いて os.replace。
        # 実行権限は旧配置物があればその mode、無ければ正本の mode を維持。
        mode = (dest.stat().st_mode if dest.is_file()
                else src.stat().st_mode) & 0o777
        fd, tmp_name = tempfile.mkstemp(dir=dest_dir,
                                        prefix=f".{src.name}.")
        try:
            with os.fdopen(fd, "wb") as fh, src.open("rb") as sfh:
                shutil.copyfileobj(sfh, fh)
            os.chmod(tmp_name, mode)
            os.replace(tmp_name, dest)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        if _sha256(dest) != src_hash:
            result["errors"].append(f"配置後 hash 不一致: {src.name}")
        else:
            result["synced"].append(src.name)
    return result


def check_registration(repo: Path) -> dict:
    """hooks.yaml 正本と registration.template.json の整合チェック。"""
    result: dict = {"ok": True, "diffs": []}
    yaml_path = repo / HOOKS_YAML_REL
    reg_path = repo / REGISTRATION_REL
    if not yaml_path.is_file() or not reg_path.is_file():
        result["ok"] = False
        result["diffs"].append(
            f"正本/生成物が無い: {HOOKS_YAML_REL} / {REGISTRATION_REL}")
        return result
    try:
        import yaml
        canon = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
    except Exception as exc:  # 解析失敗も乖離として報告（落とさない）
        result["ok"] = False
        result["diffs"].append(f"解析失敗: {type(exc).__name__}: {exc}")
        return result

    canon_hooks = {h.get("id"): h for h in canon.get("hooks") or []}
    reg_hooks = {h.get("id"): h for h in reg.get("hooks") or []}
    for hid in sorted(set(canon_hooks) | set(reg_hooks)):
        if hid not in reg_hooks:
            result["diffs"].append(f"{hid}: registration に無い")
            continue
        if hid not in canon_hooks:
            result["diffs"].append(f"{hid}: hooks.yaml に無い")
            continue
        c, r = canon_hooks[hid], reg_hooks[hid]
        if c.get("poll_sec") != r.get("poll_interval_secs"):
            result["diffs"].append(
                f"{hid}: poll 正本={c.get('poll_sec')} "
                f"生成物={r.get('poll_interval_secs')}")
        expected_register = c.get("execution", "local") != "central"
        if r.get("register") is not expected_register:
            result["diffs"].append(
                f"{hid}: register 生成物={r.get('register')} "
                f"期待={expected_register}（execution="
                f"{c.get('execution', 'local')}）")
        script = c.get("script")
        if script != r.get("script"):
            result["diffs"].append(
                f"{hid}: script 正本={script} 生成物={r.get('script')}")
        elif script and not (repo / DIST_REL / script).is_file():
            result["diffs"].append(f"{hid}: script 実在しない: {script}")
    result["ok"] = not result["diffs"]
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="配布スクリプト同期＋登録整合")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--dest", default=str(Path.home() / "hooks" / "scripts"))
    ap.add_argument("--state",
                    default=str(Path.home() / "hooks" / "state"
                                / "script-sync"))
    ap.add_argument("--src", default=None,
                    help="配布元（既定 <repo>/tools-dist/hooks）")
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    src_dir = Path(args.src) if args.src else repo / DIST_REL
    out = {
        "scripts": sync_scripts(src_dir, Path(args.dest), Path(args.state)),
        "registration": check_registration(repo),
    }
    print(json.dumps(out, ensure_ascii=False))
    bad = bool(out["scripts"]["errors"]) or not out["registration"]["ok"]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
