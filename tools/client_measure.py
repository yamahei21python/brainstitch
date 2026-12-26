"""muse-brain thin client の下位モジュール: ローカル計測と status 生成。

hash とメタデータのみを扱い、本文は読んでも保持しない。
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from client_core import (  # noqa: E402
    CLIENT_VERSION,
    FORBIDDEN_KEYS,
    STATUS_SCHEMA,
    ClientError,
    Config,
    _http_json,
    _safe_join,
    measure_file,
)

__all__ = [
    "load_hook_registry", "hook_script_path", "measure_local", "detect_drift",
    "build_status", "assert_no_body", "report_status",
]

def load_hook_registry(cfg: Config) -> dict[str, dict] | None:
    """hook 登録一覧（取得可能な範囲）。

    アダプタ層の接点: 各実行基盤（Muse hooks / cron / systemd 等）が
    [{id, poll_sec, enabled}] 形式の JSON を書き出し、そのパスを
    MUSE_BRAIN_HOOKS_REGISTRY で渡す。未設定・読めない場合は None
    （= 登録状態不明。乖離としては扱わない）。
    """
    if cfg.hooks_registry is None or not cfg.hooks_registry.is_file():
        return None
    try:
        raw = json.loads(cfg.hooks_registry.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    entries = raw.get("hooks") if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        return None
    out: dict[str, dict] = {}
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            out[entry["id"]] = {
                "poll_sec": entry.get("poll_sec"),
                "enabled": entry.get("enabled", True),
            }
    return out


def hook_script_path(cfg: Config, hook_id: str) -> Path:
    """hook スクリプトの実配置。慣習として <id>.sh。

    hooks_dir 設定時はそこが「あるべき配置先」なので、無ければ missing として
    検知する（repo 内の配布元で代替計測しない）。未設定時のみ repo 内を見る。
    """
    if cfg.hooks_dir is not None:
        return cfg.hooks_dir / f"{hook_id}.sh"
    for path in (cfg.deploy_repo / "tools-dist" / "hooks" / f"{hook_id}.sh",
                 cfg.deploy_repo / "hooks" / f"{hook_id}.sh"):
        if path.exists() or path.is_symlink():
            return path
    return cfg.deploy_repo / "tools-dist" / "hooks" / f"{hook_id}.sh"


def measure_local(cfg: Config, desired: dict) -> dict:
    registry = load_hook_registry(cfg)

    scripts = []
    for script in desired["scripts"]:
        rel = script["path"]
        if cfg.scripts_dir is not None:
            target = _safe_join(cfg.scripts_dir, rel)
            location = "scripts_dir"
        else:
            target = _safe_join(cfg.deploy_repo, rel)
            location = "repo"
        measured = measure_file(target)
        scripts.append({"path": rel, "location": location, **measured})

    core_files = []
    for core in desired["core_files"]:
        # コアファイルの「あるべき配置先」は home。repo 内の正本で代替計測すると
        # 未配置・symlink 消失を見逃すため、home のみを計測する。
        key = core["key"]
        measured = measure_file(_safe_join(cfg.home, key))
        core_files.append({"key": key, "method": core["method"],
                           "location": "home", **measured})

    hooks = []
    for hook in desired["hooks"]:
        path = hook_script_path(cfg, hook["id"])
        measured = measure_file(path)
        entry = {
            "id": hook["id"],
            "script_exists": measured["exists"],
            "script_sha256": measured["sha256"],
            "registered": None,       # None = 取得不能（不明）
            "poll_sec": None,
            "enabled": None,
        }
        if registry is not None:
            reg = registry.get(hook["id"])
            entry["registered"] = reg is not None
            if reg is not None:
                entry["poll_sec"] = reg.get("poll_sec")
                entry["enabled"] = reg.get("enabled")
        hooks.append(entry)

    return {"scripts": scripts, "core_files": core_files, "hooks": hooks}


# --------------------------------------------------------------------------
# 乖離検知（hash 照合）
# --------------------------------------------------------------------------

def detect_drift(desired: dict, measured: dict) -> list[dict]:
    drifts: list[dict] = []

    def add(kind: str, target: str, reason: str,
            expected: str | None = None, actual: str | None = None) -> None:
        drifts.append({"kind": kind, "target": target, "reason": reason,
                       "expected_sha256": expected, "actual_sha256": actual})

    measured_scripts = {s["path"]: s for s in measured["scripts"]}
    for script in desired["scripts"]:
        m = measured_scripts.get(script["path"], {})
        if not m.get("exists"):
            add("script", script["path"], "missing", script["sha256"], None)
        elif m.get("sha256") != script["sha256"]:
            add("script", script["path"], "hash_mismatch",
                script["sha256"], m.get("sha256"))

    measured_core = {c["key"]: c for c in measured["core_files"]}
    for core in desired["core_files"]:
        # enabled: false（content-sync 無効）の core は同期対象外。
        # home 側が正本と違って当然のため drift にしない
        # （MEMORY/alignment 等の恒常 drift 防止。修復側も同様に除外）。
        if core.get("enabled") is False:
            continue
        m = measured_core.get(core["key"], {})
        if not m.get("exists"):
            add("core_file", core["key"], "missing", core["sha256"], None)
            continue
        if core["method"] == "symlink" and m.get("location") == "home" \
                and not m.get("is_symlink"):
            add("core_file", core["key"], "not_symlink",
                core["sha256"], m.get("sha256"))
        elif m.get("sha256") != core["sha256"]:
            add("core_file", core["key"], "hash_mismatch",
                core["sha256"], m.get("sha256"))

    measured_hooks = {h["id"]: h for h in measured["hooks"]}
    for hook in desired["hooks"]:
        m = measured_hooks.get(hook["id"], {})
        if not m.get("script_exists"):
            add("hook", hook["id"], "script_missing", hook["script_sha256"], None)
        elif m.get("script_sha256") != hook["script_sha256"]:
            add("hook", hook["id"], "script_hash_mismatch",
                hook["script_sha256"], m.get("script_sha256"))
        # 登録状態が取得できた場合のみ照合する（不明は乖離にしない）
        if m.get("registered") is False:
            add("hook", hook["id"], "not_registered")
        elif m.get("registered") is True:
            if m.get("enabled") is False:
                add("hook", hook["id"], "disabled")
            if isinstance(m.get("poll_sec"), int) and m["poll_sec"] != hook["poll_sec"]:
                add("hook", hook["id"], "poll_mismatch")
    return drifts


def build_status(cfg: Config, desired: dict, desired_source: str,
                 measured: dict, drifts: list[dict]) -> dict:
    # 変更制御 ACK 用: ホーム固定パスの現物 hash を key→sha256 で併記する
    # （本文は載せない。既存 status_reports を拡張するだけで新しい ACK 基盤は作らない）。
    core_hashes = {
        c["key"]: c.get("sha256") for c in measured.get("core_files", [])
        if isinstance(c, dict) and isinstance(c.get("key"), str)
    }
    status = {
        "schema": STATUS_SCHEMA,
        "agent": cfg.agent,
        "reported_at": datetime.now(timezone.utc).isoformat(),
        "desired_commit": desired["commit"],
        "desired_source": desired_source.split(":", 1)[0],  # deploy のみ
        "conformance": "ok" if not drifts else "drift",
        "drifts": drifts,
        "core_hashes": core_hashes,
        "measured": measured,
        "client": {"version": CLIENT_VERSION, "platform": platform.system()},
    }
    assert_no_body(status)
    return status


def assert_no_body(obj: object, path: str = "$") -> None:
    """status に本文系キーが混ざっていないことを保証する。"""
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.lower() in FORBIDDEN_KEYS:
                raise ClientError(f"forbidden key in status payload: {path}.{key}")
            assert_no_body(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            assert_no_body(value, f"{path}[{i}]")


def report_status(cfg: Config, status: dict, dry_run: bool) -> dict:
    if dry_run:
        return {"dry_run": True, "would_post_to": f"{cfg.api_base}/v1/status",
                "status": status}
    if not cfg.api_base:
        raise ClientError("MUSE_BRAIN_API_BASE not configured; cannot report")
    if not cfg.token:
        raise ClientError("token not configured; cannot report")
    return _http_json("POST", f"{cfg.api_base}/v1/status",
                      cfg.token, cfg.timeout, payload=status)
