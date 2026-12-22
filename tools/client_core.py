#!/usr/bin/env python3
"""muse-brain thin client の下位モジュール: 設定・desired 取得・検証。

client.py から分割した実装。外部 I/O は API 取得とローカル desired の読み取り
のみで、本文は一切保持しない（hash とメタデータだけを扱う）。
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

try:
    import requests
except ImportError:  # 任意依存: 無い環境では urllib へ縮退する
    requests = None  # type: ignore[assignment]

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


__all__ = [
    "CLIENT_VERSION", "DESIRED_SCHEMA", "DESIRED_SCHEMAS", "STATUS_SCHEMA",
    "HEX64", "FORBIDDEN_KEYS", "ClientError", "Config", "load_config",
    "validate_desired", "local_desired_candidates", "fetch_desired",
    "sha256_file", "measure_file", "_safe_join", "_is_sha256",
    "_is_legacy_core_key", "_http_json", "_http_send", "_desired_cache_paths",
    "_atomic_cache_write", "_fetch_desired_api",
]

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


# redirect で別 origin へ渡してはいけないヘッダ（認証・署名・cookie）。
_SENSITIVE_HEADERS = {
    "authorization", "proxy-authorization", "cookie",
    "x-brain-timestamp", "x-brain-nonce", "x-brain-signature",
}
# 署名は method/path/body に紐づくため、同一 origin でも遷移先が
# 変われば無効。署名ヘッダだけはその場合も落とす。
_SIGNATURE_HEADERS = {
    "x-brain-timestamp", "x-brain-nonce", "x-brain-signature",
}
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 5


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urllib.parse.urlsplit(url)
    port = parts.port
    if port is None:
        port = {"https": 443, "http": 80}.get(parts.scheme.lower())
    return (parts.scheme.lower(), (parts.hostname or "").lower(), port)


def _redirect_target(method: str, url: str, headers: dict,
                     data: bytes | None, status: int,
                     location: str | None):
    """redirect 先の (method, url, headers, data)。追わない場合は None。

    別 origin へは認証・署名ヘッダを渡さない。署名ヘッダは遷移で
    method/path/body が変わる場合も落とす（再署名できないため）。
    """
    if status not in _REDIRECT_STATUSES or not location:
        return None
    next_url = urllib.parse.urljoin(url, location)
    if urllib.parse.urlsplit(next_url).scheme not in ("http", "https"):
        return None
    next_method, next_data = method, data
    if status == 303 or (status in (301, 302) and method not in ("GET", "HEAD")):
        next_method, next_data = "GET", None
    next_headers = dict(headers)
    if _origin(next_url) != _origin(url):
        next_headers = {k: v for k, v in next_headers.items()
                        if k.lower() not in _SENSITIVE_HEADERS
                        and k.lower() != "if-none-match"}
    old = urllib.parse.urlsplit(url)
    new = urllib.parse.urlsplit(next_url)
    if (next_method, new.path, new.query, next_data) != \
            (method, old.path, old.query, data):
        next_headers = {k: v for k, v in next_headers.items()
                        if k.lower() not in _SIGNATURE_HEADERS}
    if next_data is None and data is not None:
        next_headers = {k: v for k, v in next_headers.items()
                        if k.lower() not in ("content-type", "content-length")}
    return next_method, next_url, next_headers, next_data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib の自動 redirect を止める（ヘッダ剥離を自前で制御するため）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_send(method: str, url: str, headers: dict,
               data: bytes | None, timeout: float) -> tuple[int, object, bytes]:
    """HTTP 往復。(status, headers, body) を返し、HTTP エラーは例外にしない。

    proxy 経由で urllib が大きい応答を途中で切る環境があるため、
    requests が使える場合はそちらを優先し、無ければ urllib へ縮退する。
    redirect は自前で追い、別 origin へ認証・署名ヘッダを渡さない。
    接続・読み取り失敗はどちらも ClientError（network error）に正規化し、
    例外文には URL 全体・query・proxy 情報を含めない（path と型名のみ）。
    """
    path = urllib.parse.urlsplit(url).path
    cur_method, cur_url, cur_headers, cur_data = method, url, dict(headers), data
    for _ in range(_MAX_REDIRECTS + 1):
        if requests is not None:
            try:
                resp = requests.request(
                    cur_method, cur_url, headers=cur_headers,
                    data=cur_data, timeout=timeout, allow_redirects=False)
                status, resp_headers, body = \
                    resp.status_code, resp.headers, resp.content
            except requests.RequestException as exc:
                raise ClientError(
                    f"{method} {path}: network error "
                    f"({type(exc).__name__})") from exc
        else:
            req = urllib.request.Request(
                cur_url, data=cur_data, headers=cur_headers,
                method=cur_method)
            opener = urllib.request.build_opener(_NoRedirect)
            try:
                with opener.open(req, timeout=timeout) as resp:
                    status, resp_headers, body = \
                        resp.status, resp.headers, resp.read()
            except urllib.error.HTTPError as exc:
                status, resp_headers = exc.code, exc.headers
                try:
                    body = exc.read() if status not in _REDIRECT_STATUSES \
                        else b""
                except Exception:
                    body = b""
                finally:
                    try:
                        exc.close()
                    except Exception:
                        pass
            except urllib.error.URLError as exc:
                raise ClientError(
                    f"{method} {path}: network error "
                    f"({type(exc.reason).__name__})") from exc
            except (http.client.HTTPException, OSError) as exc:
                raise ClientError(
                    f"{method} {path}: network error "
                    f"({type(exc).__name__})") from exc
        location = resp_headers.get("Location") if resp_headers else None
        target = _redirect_target(cur_method, cur_url, cur_headers,
                                  cur_data, status, location)
        if target is None:
            return status, resp_headers, body
        cur_method, cur_url, cur_headers, cur_data = target
    raise ClientError(f"{method} {path}: too many redirects")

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
    code, _resp_headers, body = _http_send(method, url, headers, data, timeout)
    if code >= 400:
        raise ClientError(
            f"{method} {urllib.parse.urlsplit(url).path}: HTTP {code}")
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
    except ValueError as exc:
        raise ClientError(
                f"{method} {urllib.parse.urlsplit(url).path}: "
                "response is not JSON") from exc
    if not isinstance(parsed, dict):
        raise ClientError(
            f"{method} {urllib.parse.urlsplit(url).path}: "
            "response is not a JSON object")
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
    code, resp_headers, body = _http_send(
        "GET", url, headers, None, cfg.timeout)
    etag = resp_headers.get("ETag") if resp_headers is not None else None
    if code == 304 and cache_json.is_file():
        cached = json.loads(cache_json.read_text(encoding="utf-8"))
        return validate_desired(cached), "api"
    if code >= 400 or code == 304:
        raise ClientError(f"GET /v1/desired: HTTP {code}")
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
# ローカルファイル計測の基本（hash とパスの安全化のみ）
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
