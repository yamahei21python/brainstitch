"""muse-brain 共通基盤（DESIGN §3/§3.7/§3.8）。

ULID・slug・path封じ込め・UTC・excerpt hash・排他ロック・退避・
ownership展開と1パス1writer検査・保護パス/レーン判定をここに集約する。
"""
from __future__ import annotations

import fcntl
import hashlib
import os
import re
import secrets
import shutil
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import yaml

ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
LEGACY_ID_RE = re.compile(r"^[0-9a-f]{32}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
UTC_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
UTC_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

PROTECTED_PREFIXES = (
    "skills/", "rules/", "tools/", "config/", ".github/", "memory/approvals/",
)
PROTECTED_FILES = ("ownership.yaml", "AGENTS.md")


def new_ulid(now_ms: int | None = None) -> str:
    ms = int(time.time() * 1000) if now_ms is None else now_ms
    time_part = []
    for _ in range(10):
        time_part.append(_CROCKFORD[ms & 31])
        ms >>= 5
    rand = secrets.randbits(80)
    rand_part = []
    for _ in range(16):
        rand_part.append(_CROCKFORD[rand & 31])
        rand >>= 5
    return "".join(reversed(time_part)) + "".join(reversed(rand_part))


def is_ulid(value) -> bool:
    return isinstance(value, str) and bool(ULID_RE.match(value))


def is_slug(value) -> bool:
    return isinstance(value, str) and bool(SLUG_RE.match(value))


def contained_path(root: Path, rel: str) -> Path:
    """rel を root 配下に封じ込める。..・絶対パス・先頭ドットを拒否（FR-8）。"""
    if not isinstance(rel, str) or not rel:
        raise ValueError(f"empty path: {rel!r}")
    if os.path.isabs(rel) or rel.startswith("."):
        raise ValueError(f"path not allowed: {rel!r}")
    parts = rel.split("/")
    if any(p in ("..", "") for p in parts):
        raise ValueError(f"path traversal: {rel!r}")
    root = root.resolve()
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"path escapes root: {rel!r}")
    return target


def slug_path(root: Path, slug: str, suffix: str = ".md") -> Path:
    if not is_slug(slug):
        raise ValueError(f"invalid slug: {slug!r}")
    return contained_path(root, slug + suffix)


def parse_utc(value):
    """UTC timestamp（Z必須）または UTC date を aware datetime にする。不正なら None。"""
    if isinstance(value, datetime):
        return value if value.tzinfo else None
    if not isinstance(value, str):
        return None
    if UTC_TS_RE.match(value):
        try:
            return datetime.strptime(value.replace("Z", "+0000"),
                                     "%Y-%m-%dT%H:%M:%S%z" if "." not in value
                                     else "%Y-%m-%dT%H:%M:%S.%f%z")
        except ValueError:
            return None
    if UTC_DATE_RE.match(value):
        try:
            d = datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return None
        return d.replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
    return None


def is_utc_ts(value) -> bool:
    return isinstance(value, str) and bool(UTC_TS_RE.match(value)) and parse_utc(value) is not None


def now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def excerpt_sha256(text: str) -> str:
    """原文抜粋（redact前）の正規化 hash（DESIGN §3.1）。"""
    norm = unicodedata.normalize("NFC", text)
    norm = re.sub(r"\s+", " ", norm).strip()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    return sha256_bytes(path.read_bytes())


def load_yaml(path: Path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def parse_frontmatter(text: str):
    """--- frontmatter --- 本文 を (dict, body) にする。無ければ (None, text)。"""
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, text
    try:
        meta = yaml.safe_load(text[4:end])
    except yaml.YAMLError:
        return None, text
    return (meta if isinstance(meta, dict) else None), text[end + 5:]


def dump_frontmatter(meta: dict, body: str) -> str:
    head = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    return f"---\n{head}---\n{body}"


def atomic_write(path: Path, data: bytes, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    if mode is not None:
        os.chmod(path, mode)


@contextmanager
def repo_lock(lock_path: Path, blocking: bool = False):
    """リポジトリ排他ロック（flock、DESIGN §3.7）。取得失敗は None を yield。"""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        try:
            fcntl.flock(fd, flags)
        except OSError:
            yield None
            return
        try:
            yield fd
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def default_state_dir() -> Path:
    return Path.home() / ".local" / "state"


def evacuate(src: Path, backup_root: Path, kind: str, rel: str | None = None) -> Path:
    """ファイルを ~/backups/<kind>/<ts>/ へ退避（dir 700、DESIGN §3.7）。"""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest_dir = backup_root / kind / ts
    dest_dir.mkdir(parents=True, exist_ok=True)
    for d in (backup_root, backup_root / kind, dest_dir):
        try:
            os.chmod(d, 0o700)
        except OSError:
            pass
    dest = dest_dir / (rel or src.name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink() or src.is_file():
        shutil.copyfile(src, dest, follow_symlinks=False) if not src.is_symlink() \
            else dest.write_text(os.readlink(src), encoding="utf-8")
    return dest


# --- glob / ownership -------------------------------------------------------

def _segment_regex(seg: str) -> str:
    if seg == "<slug>":
        return r"[a-z0-9][a-z0-9-]{0,63}"
    out = []
    for ch in seg:
        if ch == "*":
            out.append(r"[^/]*")
        elif ch == "?":
            out.append(r"[^/]")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def glob_match(pattern: str, path: str) -> bool:
    """** / * / <slug> を含む glob 照合。"""
    pat_parts = pattern.split("/")
    path_parts = path.split("/")

    def rec(pi: int, si: int) -> bool:
        if pi == len(pat_parts):
            return si == len(path_parts)
        if pat_parts[pi] == "**":
            return any(rec(pi + 1, k) for k in range(si, len(path_parts) + 1))
        if si >= len(path_parts):
            return False
        if not re.fullmatch(_segment_regex(pat_parts[pi]), path_parts[si]):
            return False
        return rec(pi + 1, si + 1)

    return rec(0, 0)


def _patterns_overlap(a: str, b: str) -> bool:
    """2つの allow パターンが同一パスに一致しうるかの保守的判定。

    完全な言語交差判定はしない。代表パス生成＋相互照合で検出する:
    各パターンの ** を0/1/2セグメント、* を代表文字列、<slug> を代表slugに
    展開した候補が相手に一致すれば重複とみなす。
    """
    def samples(pat: str):
        parts = pat.split("/")
        variants = [[]]
        for seg in parts:
            nxt = []
            for v in variants:
                if seg == "**":
                    nxt += [v, v + ["x"], v + ["x", "y"]]
                elif seg == "<slug>":
                    nxt.append(v + ["abc"])
                elif "*" in seg:
                    nxt.append(v + [seg.replace("*", "x")])
                else:
                    nxt.append(v + [seg])
            variants = nxt[:64]
        return ["/".join(v) for v in variants if v]

    return any(glob_match(b, s) for s in samples(a)) or \
        any(glob_match(a, s) for s in samples(b))


# modes.yaml で排他を解決するパス（DESIGN §3.8）
_MODE_EXCLUSIVE = {
    "memory_index": {
        "A": ("memory-job", "agents/{agent}/memory/sources/index.md"),
        "B": ("memory-postprocess", "agents/{agent}/memory/sources/index.md"),
    },
    "user_md": {
        "A": ("memory-job", "agents/{agent}/USER.md"),
        "B": ("memory-postprocess", "agents/{agent}/USER.md"),
    },
}


def effective_ownership(repo: Path, agent: str = "example-agent") -> dict:
    """ownership.yaml を modes.yaml で解決し {writer: {allow, exclude, designated}} を返す。"""
    own = load_yaml(repo / "ownership.yaml") or {}
    modes = {}
    modes_path = repo / "config" / "modes.yaml"
    if modes_path.is_file():
        modes = (load_yaml(modes_path) or {}).get("modes", {}) or {}
    writers = {}
    for name, spec in (own.get("writers") or {}).items():
        spec = spec or {}
        writers[name] = {
            "allow": [p.replace("{agent}", agent) for p in spec.get("allow") or []],
            "exclude": [p.replace("{agent}", agent) for p in spec.get("exclude") or []],
            "designated": spec.get("designated"),
            "mode": spec.get("mode"),
        }
    for key, table in _MODE_EXCLUSIVE.items():
        chosen = modes.get(key, "B")
        for mode, (writer, pat) in table.items():
            pat = pat.replace("{agent}", agent)
            if mode != chosen and writer in writers:
                writers[writer]["allow"] = [p for p in writers[writer]["allow"] if p != pat]
    return writers


def ownership_errors(repo: Path, agent: str = "example-agent") -> list[str]:
    """1パス1writer 検査（非 human writer の allow 重複は error、FR-6）。"""
    writers = effective_ownership(repo, agent)
    errors = []
    names = [n for n in writers if n != "human"]
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            for pa in writers[a]["allow"]:
                for pb in writers[b]["allow"]:
                    # 例外: curator の inbox 削除権限（DESIGN §3.8 明記）は
                    # agent の inbox 書込と同一パスだが削除のみのため排他対象外。
                    if {a, b} == {"agent", "curator"} and \
                            "/inbox/" in pa and "/inbox/" in pb:
                        continue
                    if _patterns_overlap(pa, pb):
                        errors.append(
                            f"ownership overlap: {a} {pa!r} vs {b} {pb!r} (1パス1writer違反)")
    return errors


def writer_for_path(writers: dict, path: str) -> str | None:
    """path を書ける非 human writer（exclude 優先）。無ければ None。"""
    for name, spec in writers.items():
        if name == "human":
            continue
        if any(glob_match(p, path) for p in spec["exclude"]):
            continue
        if any(glob_match(p, path) for p in spec["allow"]):
            return name
    return None


def is_protected(path: str) -> bool:
    return path in PROTECTED_FILES or path.startswith(PROTECTED_PREFIXES)


def lane_for_paths(paths) -> str:
    """保護パスを含む commit は review、それ以外は sync（DESIGN §5.9）。"""
    return "review" if any(is_protected(p) for p in paths) else "sync"


def estimate_tokens(text: str) -> int:
    """概算トークン数。CJKは約1字=1トークン、その他は約4字=1トークン。

    hot予算をKBとトークンの両方で測るための概算（BEST_PRACTICES §3.2-4）。
    正確なtokenizerではない。超過判定の補助に使う。
    """
    cjk = sum(1 for ch in text if "\u3000" <= ch <= "\u9fff" or "\uf900" <= ch <= "\uffef")
    other = len(text) - cjk
    return cjk + (other + 3) // 4
