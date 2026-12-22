#!/usr/bin/env python3
"""muse-brain 薄いクライアント（中央実行基盤 B案）。

GitHub repo=正本 / GHA=バッチ / Cloudflare Workers=同期API に対して、
各 agent 側で動く最小クライアント。Muse 固有の前提を持たず、
Python 3.10+ 標準ライブラリのみで動く（他の AI / 素の cron からも実行可）。

やること:
  1. desired state（あるべき状態、schema:1）を取得する。
     API (GET /v1/desired?agent=X) を優先し、失敗したらローカル repo の
     desired JSON へフォールバックする。
  2. ローカル実状態を計測する（スクリプト / コアファイル / hook スクリプトの
     sha256 と存在・symlink 状態。hook 登録一覧は取得可能な範囲のみ）。
  3. hash 照合で乖離（drift）を検知する。本文は一切扱わない。
  4. status（hash とメタデータのみ）を POST /v1/status へ報告する。
  5. 安全な自動修復（配布スクリプト配置・symlink 張り直しのみ）。
     既定は dry-run で、--apply を付けたときだけ実施する。

設定は agent.env 方式（tools/agent.env.example 参照）。実トークンは
この repo に書かず、環境変数か agent.env（mode 600、repo 外）か
トークンファイルで渡す。トークン値は出力・ログに一切出さない。

使い方:
  client.py check    # desired 取得→計測→照合。JSON を表示。乖離ありで exit 2
  client.py report   # check + POST /v1/status（--dry-run で表示のみ）
  client.py repair   # 修復計画を表示（--apply で実施）
共通オプション: --env-file PATH --agent NAME --api-base URL --repo PATH
                --home PATH --desired-file PATH --timeout SEC
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_api import sign_headers  # noqa: E402
from envfile import expand_path, parse_env_file  # noqa: E402

CLIENT_VERSION = "0.1.0"
DESIRED_SCHEMA = 2
DESIRED_SCHEMAS = (1, 2)
STATUS_SCHEMA = 1
HEX64 = set("0123456789abcdef")

# status に載せてはいけないキー（本文混入防止）。Workers 側でも同じ検証をする。
FORBIDDEN_KEYS = {"body", "content", "text", "contents", "file_content", "prompt"}


class ClientError(Exception):
    pass


# --------------------------------------------------------------------------
# 設定（agent.env 方式）
# --------------------------------------------------------------------------

@dataclass
class Config:
    agent: str = ""
    api_base: str = ""           # 例: https://muse-brain-sync.<sub>.workers.dev
    token: str = ""              # 実値は出力しない
    repo: Path = field(default_factory=lambda: Path.cwd())
    home: Path = field(default_factory=Path.home)
    desired_file: Path | None = None
    scripts_dir: Path | None = None   # 配布スクリプト配置先（未設定なら repo 内を計測）
    hooks_dir: Path | None = None     # hook スクリプト配置先
    hooks_registry: Path | None = None  # hook 登録一覧 JSON（アダプタ層の接点）
    cache_dir: Path | None = None     # desired/ETag キャッシュ（既定 ~/.cache/muse-brain）
    timeout: float = 10.0

    def public_dict(self) -> dict:
        """トークンを含まない設定表示用 dict。"""
        return {
            "agent": self.agent,
            "api_base": self.api_base or None,
            "token_set": bool(self.token),
            "repo": str(self.repo),
            "home": str(self.home),
            "scripts_dir": str(self.scripts_dir) if self.scripts_dir else None,
            "hooks_dir": str(self.hooks_dir) if self.hooks_dir else None,
            "hooks_registry": str(self.hooks_registry) if self.hooks_registry else None,
            "cache_dir": str(self.cache_dir) if self.cache_dir else None,
        }


def load_config(env_file: Path | None = None,
                environ: dict[str, str] | None = None) -> Config:
    """優先順位: 環境変数 > agent.env ファイル > 既定値。

    env ファイルの探索: --env-file / $MUSE_BRAIN_ENV_FILE /
    ~/.config/muse-brain/agent.env（存在すれば）。
    """
    environ = dict(os.environ if environ is None else environ)
    file_vars: dict[str, str] = {}
    candidate = env_file
    if candidate is None and environ.get("MUSE_BRAIN_ENV_FILE"):
        candidate = expand_path(environ["MUSE_BRAIN_ENV_FILE"])
    if candidate is None:
        default = Path.home() / ".config" / "muse-brain" / "agent.env"
        candidate = default if default.is_file() else None
    if candidate is not None:
        if not candidate.is_file():
            raise ClientError(f"env file not found: {candidate}")
        file_vars = parse_env_file(candidate)

    def get(key: str, default: str = "") -> str:
        return environ.get(key) or file_vars.get(key) or default

    token = get("MUSE_BRAIN_TOKEN")
    token_file = get("MUSE_BRAIN_TOKEN_FILE")
    if not token and token_file:
        p = expand_path(token_file)
        if p.is_file():
            token = p.read_text(encoding="utf-8").strip()

    cfg = Config(
        agent=get("MUSE_BRAIN_AGENT"),
        api_base=get("MUSE_BRAIN_API_BASE").rstrip("/"),
        token=token,
        repo=expand_path(get("MUSE_BRAIN_REPO", ".")),
        home=expand_path(get("MUSE_BRAIN_HOME", str(Path.home()))),
        timeout=float(get("MUSE_BRAIN_TIMEOUT", "10")),
    )
    for attr, key in (("desired_file", "MUSE_BRAIN_DESIRED_FILE"),
                      ("scripts_dir", "MUSE_BRAIN_SCRIPTS_DIR"),
                      ("hooks_dir", "MUSE_BRAIN_HOOKS_DIR"),
                      ("hooks_registry", "MUSE_BRAIN_HOOKS_REGISTRY"),
                      ("cache_dir", "MUSE_BRAIN_CACHE_DIR")):
        value = get(key)
        if value:
            setattr(cfg, attr, expand_path(value))
    return cfg


# --------------------------------------------------------------------------
# desired state
# --------------------------------------------------------------------------

def _is_sha256(value: object) -> bool:
    return (isinstance(value, str) and len(value) == 64
            and all(c in HEX64 for c in value))


def _is_legacy_core_key(key: str) -> bool:
    """旧 schema（key=repo 相対）の core key を検出する。"""
    return (key.startswith("build/") or key.startswith("agents/")
            or key == "ownership.yaml"
            or (key.startswith("config/") and key != "config/skills.yaml"))


def validate_desired(desired: object) -> dict:
    """desired JSON（schema:1）の形を検証する。生成側は別担当。"""
    if not isinstance(desired, dict):
        raise ClientError("desired is not an object")
    if desired.get("schema") not in DESIRED_SCHEMAS:
        raise ClientError(
            f"unsupported desired schema: {desired.get('schema')!r}")
    for key in ("commit", "agent"):
        if not isinstance(desired.get(key), str) or not desired[key]:
            raise ClientError(f"desired.{key} missing")
    if "generated_at" in desired and desired["generated_at"] is not None \
            and not isinstance(desired["generated_at"], str):
        raise ClientError("desired.generated_at invalid")
    for key in ("hooks", "core_files", "scripts"):
        if not isinstance(desired.get(key), list):
            raise ClientError(f"desired.{key} must be a list")
    for key, id_field in (("hooks", "id"), ("core_files", "key"),
                          ("scripts", "path")):
        seen: set = set()
        for item in desired[key]:
            if not isinstance(item, dict):
                raise ClientError(f"desired.{key}[] must be an object")
            ident = item.get(id_field)
            if not isinstance(ident, str) or not ident:
                raise ClientError(f"desired.{key}[].{id_field} missing")
            if ident in seen:
                raise ClientError(
                    f"desired.{key} duplicate {id_field}: {ident}")
            seen.add(ident)
    for hook in desired["hooks"]:
        if not isinstance(hook.get("poll_sec"), int) or hook["poll_sec"] <= 0:
            raise ClientError(f"desired.hooks[{hook.get('id')}].poll_sec invalid")
        if not _is_sha256(hook.get("script_sha256")):
            raise ClientError(f"desired.hooks[{hook['id']}].script_sha256 invalid")
    for core in desired["core_files"]:
        if _is_legacy_core_key(core["key"]):
            raise ClientError(
                f"desired.core_files legacy key (version mismatch): {core['key']}")
        if not _is_sha256(core.get("sha256")):
            raise ClientError(f"desired.core_files[{core['key']}].sha256 invalid")
        if core.get("method") not in ("symlink", "copy", "hot"):
            raise ClientError(f"desired.core_files[{core['key']}].method invalid")
        source = core.get("source")
        if source is not None and (not isinstance(source, str) or not source):
            raise ClientError(f"desired.core_files[{core['key']}].source invalid")
    for script in desired["scripts"]:
        if not _is_sha256(script.get("sha256")):
            raise ClientError(f"desired.scripts[{script['path']}].sha256 invalid")
    return desired


def _http_json(method: str, url: str, token: str, timeout: float,
               payload: dict | None = None) -> dict:
    data = None
    headers = {"Accept": "application/json", "User-Agent": f"muse-brain-client/{CLIENT_VERSION}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    headers.update(sign_headers(method, url, data, token))
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except Exception:
            pass
        raise ClientError(
            f"{method} {urllib.parse.urlsplit(url).path}: HTTP {code}") \
            from exc
    except urllib.error.URLError as exc:
        raise ClientError(
            f"{method} {urllib.parse.urlsplit(url).path}: "
            f"network error ({exc.reason})") from exc
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
    except ValueError as exc:
        raise ClientError(f"{method} {url}: response is not JSON") from exc
    if not isinstance(parsed, dict):
        raise ClientError(f"{method} {url}: response is not a JSON object")
    return parsed


def local_desired_candidates(cfg: Config) -> list[Path]:
    if cfg.desired_file is not None:
        return [cfg.desired_file]
    return [
        cfg.repo / "desired" / f"{cfg.agent}.json",
        cfg.repo / "index" / f"desired-{cfg.agent}.json",
        cfg.repo / "desired.json",
    ]


def _desired_cache_paths(cfg: Config) -> tuple[Path, Path]:
    base = cfg.cache_dir if cfg.cache_dir is not None \
        else cfg.home / ".cache" / "muse-brain"
    return (base / f"desired-{cfg.agent}.json",
            base / f"desired-{cfg.agent}.etag")


def _atomic_cache_write(path: Path, text: str) -> None:
    """キャッシュを mode 600 の一時ファイル経由で置換する。"""
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _fetch_desired_api(cfg: Config) -> tuple[dict, str]:
    """ETag/If-None-Match 対応の API 取得（304 はキャッシュ JSON を使う）。"""
    url = (f"{cfg.api_base}/v1/desired?"
           + urllib.parse.urlencode({"agent": cfg.agent}))
    cache_json, etag_file = _desired_cache_paths(cfg)
    headers = {"Accept": "application/json",
               "User-Agent": f"muse-brain-client/{CLIENT_VERSION}"}
    if cfg.token:
        headers["Authorization"] = f"Bearer {cfg.token}"
    if etag_file.is_file() and cache_json.is_file():
        try:
            etag = etag_file.read_text(encoding="utf-8").strip()
            if etag:
                headers["If-None-Match"] = etag
        except OSError:
            pass
    headers.update(sign_headers("GET", url, None, cfg.token))
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as resp:
            body = resp.read()
            etag = resp.headers.get("ETag")
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except Exception:
            pass
        if code == 304 and cache_json.is_file():
            cached = json.loads(cache_json.read_text(encoding="utf-8"))
            return validate_desired(cached), "api"
        raise ClientError(f"GET /v1/desired: HTTP {code}") from exc
    except urllib.error.URLError as exc:
        raise ClientError(
            f"GET /v1/desired: network error ({exc.reason})") from exc
    try:
        desired = json.loads(body.decode("utf-8")) if body else {}
        if "schema" not in desired and isinstance(desired.get("desired"), dict):
            desired = desired["desired"]
        desired = validate_desired(desired)
    except ValueError as exc:
        raise ClientError(f"GET /v1/desired: bad response ({exc})") from exc
    try:
        cache_json.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        payload = json.dumps(desired, ensure_ascii=False, sort_keys=True)
        _atomic_cache_write(cache_json, payload)
        if etag:
            _atomic_cache_write(etag_file, etag)
    except OSError:
        pass
    return desired, "api"


def fetch_desired(cfg: Config) -> tuple[dict, str]:
    """(desired, source) を返す。API 優先、失敗時はローカル repo へフォールバック。"""
    errors: list[str] = []
    if cfg.api_base:
        try:
            return _fetch_desired_api(cfg)
        except Exception as exc:  # ネットワーク・HTTP・検証すべてフォールバック対象
            errors.append(f"api: {type(exc).__name__}: {exc}")
    for path in local_desired_candidates(cfg):
        if path.is_file():
            desired = json.loads(path.read_text(encoding="utf-8"))
            return validate_desired(desired), f"local:{path}"
    detail = "; ".join(errors) if errors else "api_base not configured"
    raise ClientError(f"desired unavailable ({detail}); no local desired JSON found")


# --------------------------------------------------------------------------
# ローカル実状態の計測（hash とメタデータのみ。本文は読んでも保持しない）
# --------------------------------------------------------------------------

def sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _safe_join(base: Path, rel: str) -> Path | None:
    """base 配下に収まる相対パスだけ許可する（絶対パス・.. での脱出を拒否）。

    最終要素が symlink（コアファイルの正規の配置形態）でもよいよう、
    解決するのは親ディレクトリまでで、判定は字面の正規化で行う。
    """
    if os.path.isabs(rel):
        return None
    normalized = os.path.normpath(rel)
    if normalized == ".." or normalized.startswith(".." + os.sep):
        return None
    return base / normalized


def measure_file(path: Path | None) -> dict:
    if path is None:
        return {"exists": False, "sha256": None, "is_symlink": False}
    is_link = path.is_symlink()
    exists = path.exists()  # 壊れた symlink は False
    return {
        "exists": exists,
        "sha256": sha256_file(path) if exists else None,
        "is_symlink": is_link,
    }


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
    for path in (cfg.repo / "tools-dist" / "hooks" / f"{hook_id}.sh",
                 cfg.repo / "hooks" / f"{hook_id}.sh"):
        if path.exists() or path.is_symlink():
            return path
    return cfg.repo / "tools-dist" / "hooks" / f"{hook_id}.sh"


def measure_local(cfg: Config, desired: dict) -> dict:
    registry = load_hook_registry(cfg)

    scripts = []
    for script in desired["scripts"]:
        rel = script["path"]
        if cfg.scripts_dir is not None:
            target = _safe_join(cfg.scripts_dir, rel)
            location = "scripts_dir"
        else:
            target = _safe_join(cfg.repo, rel)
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
    status = {
        "schema": STATUS_SCHEMA,
        "agent": cfg.agent,
        "reported_at": datetime.now(timezone.utc).isoformat(),
        "desired_commit": desired["commit"],
        "desired_source": desired_source.split(":", 1)[0],  # api / local のみ
        "conformance": "ok" if not drifts else "drift",
        "drifts": drifts,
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


# --------------------------------------------------------------------------
# 安全な自動修復（dry-run 既定。--apply で初めて実施）
# 対象は配布スクリプト配置と symlink 張り直しのみ:
#   - 通常ファイルの上書き・削除はしない
#   - 配置元（repo）の hash が desired と一致する場合だけ配置する
#   - 配置は一時ファイル経由の原子的な置換
# --------------------------------------------------------------------------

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
    drift_keys = {(d["kind"], d["target"]) for d in drifts}

    for script in desired["scripts"]:
        if ("script", script["path"]) not in drift_keys:
            continue
        source = _safe_join(cfg.repo, script["path"])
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
        source = cfg.repo / "tools-dist" / "hooks" / f"{hook['id']}.sh"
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
        source = _safe_join(cfg.repo, source_rel)
        if destination is None or source is None:
            actions.append(RepairAction(f"relink_core_file", core["key"],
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


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def run_check(cfg: Config) -> tuple[dict, dict, list[dict]]:
    if not cfg.agent:
        raise ClientError("agent not configured (MUSE_BRAIN_AGENT)")
    desired, source = fetch_desired(cfg)
    if desired["agent"] != cfg.agent:
        raise ClientError(
            f"desired agent mismatch: desired={desired['agent']} config={cfg.agent}")
    measured = measure_local(cfg, desired)
    drifts = detect_drift(desired, measured)
    status = build_status(cfg, desired, source, measured, drifts)
    return desired, status, drifts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="muse-brain thin client")
    parser.add_argument("command", choices=["check", "report", "repair"])
    parser.add_argument("--env-file", type=Path, default=None)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--api-base", default=None)
    parser.add_argument("--repo", type=Path, default=None)
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--desired-file", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true",
                        help="report: 送信せず表示のみ / repair: 既定動作")
    parser.add_argument("--apply", action="store_true",
                        help="repair: 実際に修復を実施する（既定は dry-run）")
    parser.add_argument("--backup-dir", type=Path, default=None,
                        help="repair: 上書き前に既存ファイルを退避するディレクトリ")
    args = parser.parse_args(argv)

    try:
        cfg = load_config(env_file=args.env_file)
        if args.agent:
            cfg.agent = args.agent
        if args.api_base:
            cfg.api_base = args.api_base.rstrip("/")
        if args.repo:
            cfg.repo = args.repo
        if args.home:
            cfg.home = args.home
        if args.desired_file:
            cfg.desired_file = args.desired_file

        desired, status, drifts = run_check(cfg)

        if args.command == "check":
            print(json.dumps(status, ensure_ascii=False, indent=2))
            return 0 if not drifts else 2
        if args.command == "report":
            result = report_status(cfg, status, dry_run=args.dry_run)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if not drifts else 2
        # repair
        if args.apply and not args.dry_run:
            with client_lock(cfg):
                actions = plan_repairs(cfg, desired, drifts)
                results = apply_repairs(actions, backup_dir=args.backup_dir)
                # 修復後に再計測して結果を報告する
                _, status_after, drifts_after = run_check(cfg)
            print(json.dumps({"dry_run": False, "actions": results,
                              "conformance_after": status_after["conformance"],
                              "drifts_after": drifts_after},
                             ensure_ascii=False, indent=2))
            return 0 if not drifts_after else 2
        actions = plan_repairs(cfg, desired, drifts)
        print(json.dumps({"dry_run": True,
                          "actions": [a.to_dict() for a in actions]},
                         ensure_ascii=False, indent=2))
        return 0 if not drifts else 2
    except ClientError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
