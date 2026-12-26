#!/usr/bin/env python3
"""research-archive: imozuru調査の状態・台帳・Box同期ツール。

imozuru本体は編集もimportもしない。連携はファイル形式とCLI手順のみ。
Python標準ライブラリのみ。削除・purge・slim実行は実装しない
（入口だけ用意し、常にエラー終了する）。

使い方の概要は SKILL.md、形式定義は references/schema.md を参照。
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
STATUSES = ("active", "watching", "parked", "sealed")
LEGAL_CLASSES = ("personal", "work", "unknown")
LICENSE_OR_LOGIN = ("public", "paywalled", "login", "unknown")
REACQUIRABLE = ("true", "false", "unknown")
# 容量トリガー: Box使用量がこれを超えたらaudit冒頭で警告する（8GiB）。
BOX_WARN_BYTES = 8 * 1024 ** 3
EXCLUDE_NAMES = {"topic.json", "manifest.jsonl",
                 ".archive-sync-checkpoint.json", ".DS_Store"}
DEFAULT_BOX_CLI = "/opt/hatch/bin/box-cli"


# ---------------------------------------------------------------- 基本部品

def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def parse_iso(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_json(path: Path, data) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def atomic_write_jsonl(path: Path, rows) -> None:
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    atomic_write_text(path, text)


def read_jsonl(path: Path):
    rows = []
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def locked_append_jsonl(path: Path, record: dict) -> None:
    """追記専用。flockで同時追記の破損を防ぐ（既存行は書き換えない）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        fh.seek(0, os.SEEK_END)
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def hash_file(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_topic_files(topic_dir: Path):
    """話題フォルダ内の台帳対象ファイル（相対パス順）。

    topic.json / manifest.jsonl 自体、ロックファイル等の作業ファイルは除く。
    archive-log.jsonl は取得記録として含める。
    """
    out = []
    for p in sorted(topic_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(topic_dir).as_posix()
        if p.name in EXCLUDE_NAMES or p.name.endswith(".lock"):
            continue
        if "__pycache__" in p.parts or p.name.startswith(".archive-"):
            continue
        out.append((rel, p))
    return out


# ---------------------------------------------------------------- topic.json

def default_topic(topic_dir: Path, owner_agent: str, status="active",
                  legal_class="unknown", tags=None, created_at=None,
                  last_touched_at=None) -> dict:
    ts = now_iso()
    return {
        "schema_version": SCHEMA_VERSION,
        "topic": topic_dir.name,
        "owner_agent": owner_agent,
        "status": status,
        "pinned": False,
        "created_at": created_at or ts,
        "last_touched_at": last_touched_at or ts,
        "sealed_at": None,
        "legal_class": legal_class,
        "tags": list(tags or []),
        "slimmed_files": [],
        "box_path": None,
    }


def load_topic(topic_dir: Path):
    path = topic_dir / "topic.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def save_topic(topic_dir: Path, topic: dict) -> None:
    # 未知キーはそのまま保持する（将来の項目追加に耐える）。
    atomic_write_json(topic_dir / "topic.json", topic)


def require_topic(topic_dir: Path) -> dict:
    topic = load_topic(topic_dir)
    if topic is None:
        raise SystemExit(f"エラー: {topic_dir}/topic.json が無いか読めません。"
                         "先に init / backfill を実行してください")
    return topic


# ---------------------------------------------------------------- manifest

def _extract_coverage(topic_dir: Path) -> dict:
    """extracts.json から {相対パス or basename: [claim識別子]} を作る。

    形式の揺れに耐えるよう再帰走査する。引用が無い話題は空dict。
    削除ゲートの判定には使わない（警告用）。
    """
    path = topic_dir / "extracts.json"
    coverage: dict[str, list] = {}
    if not path.is_file():
        return coverage
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return coverage

    def add(file_value, claim_id):
        if not isinstance(file_value, str) or not file_value:
            return
        for key in {file_value, Path(file_value).name}:
            lst = coverage.setdefault(key, [])
            if claim_id is not None and claim_id not in lst:
                lst.append(claim_id)

    def walk(node, claim_id=None):
        if isinstance(node, dict):
            cid = node.get("claim_id", node.get("id", claim_id))
            if cid is None and isinstance(node.get("claim"), str):
                cid = node["claim"][:80]
            for key in ("file", "path", "source", "source_file"):
                if key in node:
                    add(node[key], cid)
            for value in node.values():
                walk(value, cid)
        elif isinstance(node, list):
            for item in node:
                walk(item, claim_id)

    walk(data)
    return coverage


def _fetch_records(topic_dir: Path):
    """archive-log > corpus > fetch-log の順で取得記録を集める。"""
    records = []
    for name in ("fetch-log.jsonl", "corpus.jsonl", "archive-log.jsonl"):
        for row in read_jsonl(topic_dir / name):
            records.append(row)  # 後勝ち（archive-logが最優先）
    return records


def _record_for(rel: str, sha256: str, records):
    stem = Path(rel).stem
    found = None
    for rec in records:
        rec_path = rec.get("path") or rec.get("file") or rec.get("local_path")
        if rec_path and Path(str(rec_path)).as_posix() == rel:
            found = rec
        elif rec.get("sha256") and rec["sha256"] == sha256:
            found = rec
        elif rec.get("name") and str(rec["name"]) == stem:
            found = rec
    return found


def _as_status_code(value):
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def build_manifest(topic_dir: Path):
    """manifest行（path順）をメモリ上で構築する。冪等。"""
    topic = load_topic(topic_dir) or {}
    slimmed = set(topic.get("slimmed_files") or [])
    old = {r.get("path"): r for r in read_jsonl(topic_dir / "manifest.jsonl")}
    records = _fetch_records(topic_dir)
    coverage = _extract_coverage(topic_dir)
    rows = []
    for rel, path in iter_topic_files(topic_dir):
        sha256 = hash_file(path, "sha256")
        rec = _record_for(rel, sha256, records) or {}
        prev = old.get(rel) or {}
        same = prev.get("sha256") == sha256
        reacq = rec.get("reacquirable", prev.get("reacquirable", "unknown"))
        if isinstance(reacq, bool):
            reacq = "true" if reacq else "false"
        if reacq not in REACQUIRABLE:
            reacq = "unknown"
        lic = rec.get("license_or_login",
                      prev.get("license_or_login", "unknown"))
        if lic not in LICENSE_OR_LOGIN:
            lic = "unknown"
        rows.append({
            "path": rel,
            "sha256": sha256,
            "size": path.stat().st_size,
            "url": rec.get("url", prev.get("url")),
            "final_url": rec.get("final_url", rec.get("resolved_url",
                                                       prev.get("final_url"))),
            "fetched_at": rec.get("fetched_at", rec.get("at",
                                                        prev.get("fetched_at"))),
            "status_code": _as_status_code(
                rec.get("status_code", rec.get("status",
                                               prev.get("status_code")))),
            "content_type": rec.get("content_type", prev.get("content_type")),
            "license_or_login": lic,
            "reacquirable": reacq,
            "provenance": rec.get("via", rec.get("origin",
                                                 rec.get("provenance",
                                                         prev.get("provenance")))),
            "extract_coverage": coverage.get(rel, coverage.get(Path(rel).name, [])),
            "box_file_id": prev.get("box_file_id") if same else None,
            "box_etag": prev.get("box_etag") if same else None,
            "box_sha1": prev.get("box_sha1") if same else None,
            "synced_at": prev.get("synced_at") if same else None,
            "state": "slimmed" if rel in slimmed else "present",
        })
    return rows


def write_manifest(topic_dir: Path):
    rows = build_manifest(topic_dir)
    atomic_write_jsonl(topic_dir / "manifest.jsonl", rows)
    return rows


# ---------------------------------------------------------------- init等

def cmd_init(args) -> int:
    topic_dir = Path(args.topic_dir).expanduser()
    owner = args.owner_agent or os.environ.get("RESEARCH_ARCHIVE_OWNER_AGENT")
    if not owner:
        print("エラー: owner_agent未指定（--owner-agent か "
              "RESEARCH_ARCHIVE_OWNER_AGENT）。勝手に決めない", file=sys.stderr)
        return 2
    topic_dir.mkdir(parents=True, exist_ok=True)
    (topic_dir / "sources").mkdir(exist_ok=True)
    existing = load_topic(topic_dir)
    if existing is None:
        if (topic_dir / "topic.json").exists():
            print("エラー: topic.jsonが存在するが読めない。上書きせず止まる",
                  file=sys.stderr)
            return 2
        save_topic(topic_dir, default_topic(
            topic_dir, owner, status=args.status,
            legal_class=args.legal_class,
            tags=[t for t in (args.tags or "").split(",") if t]))
        created = True
    else:
        created = False  # 既存は壊さない（冪等）
    if not (topic_dir / "archive-log.jsonl").exists():
        atomic_write_text(topic_dir / "archive-log.jsonl", "")
    rows = write_manifest(topic_dir)
    print(json.dumps({"topic": topic_dir.name, "topic_json_created": created,
                      "owner_agent": (load_topic(topic_dir) or {}).get("owner_agent"),
                      "manifest_rows": len(rows)}, ensure_ascii=False))
    return 0


def cmd_log_fetch(args) -> int:
    topic_dir = Path(args.topic_dir).expanduser()
    require_topic(topic_dir)
    rel = args.path
    rel_path = Path(rel)
    if not rel or rel_path.is_absolute() or ".." in rel_path.parts:
        print("エラー: --pathは話題フォルダ内の相対パスで指定する",
              file=sys.stderr)
        return 2
    target = topic_dir / rel
    record = {
        "url": args.url,
        "final_url": args.final_url,
        "fetched_at": args.fetched_at or now_iso(),
        "status_code": args.status_code,
        "content_type": args.content_type,
        "license_or_login": args.license_or_login,
        "reacquirable": args.reacquirable,
        "path": rel,
        "sha256": hash_file(target, "sha256") if target.is_file() else None,
        "size": target.stat().st_size if target.is_file() else None,
        "via": args.via,
    }
    locked_append_jsonl(topic_dir / "archive-log.jsonl", record)
    print(json.dumps(record, ensure_ascii=False))
    return 0


def cmd_manifest(args) -> int:
    topic_dir = Path(args.topic_dir).expanduser()
    require_topic(topic_dir)
    rows = write_manifest(topic_dir)
    missing_sha = sum(1 for r in rows if not r["sha256"])
    print(json.dumps({"topic": topic_dir.name, "rows": len(rows),
                      "sha256_missing": missing_sha,
                      "total_bytes": sum(r["size"] for r in rows)},
                     ensure_ascii=False))
    return 0


def _snapshot(root: Path):
    """既存ファイル総数・総バイト（状態・台帳ファイルを除く）。"""
    count = total = 0
    for topic_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for _rel, path in iter_topic_files(topic_dir):
            if path.name == "archive-log.jsonl":
                continue
            count += 1
            total += path.stat().st_size
    return count, total


def cmd_backfill(args) -> int:
    root = Path(args.root).expanduser()
    owner = args.owner_agent or os.environ.get("RESEARCH_ARCHIVE_OWNER_AGENT")
    if not owner:
        print("エラー: owner_agent未指定。勝手に決めない", file=sys.stderr)
        return 2
    if not root.is_dir():
        print(f"エラー: {root} が無い", file=sys.stderr)
        return 2
    before = _snapshot(root)
    results = []
    topics = [root / args.topic] if args.topic else \
        sorted(p for p in root.iterdir()
               if p.is_dir() and not p.name.startswith((".", "_")))
    for topic_dir in topics:
        if not topic_dir.is_dir():
            print(f"エラー: {topic_dir} が無い", file=sys.stderr)
            return 2
        existing = load_topic(topic_dir)
        if existing is None and (topic_dir / "topic.json").exists():
            print(f"エラー: {topic_dir}/topic.json が読めない。上書きせず止まる",
                  file=sys.stderr)
            return 2
        created = False
        if existing is None:
            mtimes = [p.stat().st_mtime for _r, p in iter_topic_files(topic_dir)]
            fmt = lambda ts: datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")  # noqa: E731
            save_topic(topic_dir, default_topic(
                topic_dir, owner, status="parked",
                created_at=fmt(min(mtimes)) if mtimes else None,
                last_touched_at=fmt(max(mtimes)) if mtimes else None))
            created = True
        rows = write_manifest(topic_dir)
        results.append({"topic": topic_dir.name, "topic_json_created": created,
                        "status": (load_topic(topic_dir) or {}).get("status"),
                        "manifest_rows": len(rows),
                        "sha256_missing": sum(1 for r in rows if not r["sha256"])})
    after = _snapshot(root)
    print(json.dumps({"owner_agent": owner, "topics": results,
                      "existing_files_before": before[0],
                      "existing_bytes_before": before[1],
                      "existing_files_after": after[0],
                      "existing_bytes_after": after[1],
                      "existing_unchanged": before == after},
                     ensure_ascii=False, indent=2))
    return 0 if before == after else 1


# ---------------------------------------------------------------- catalog

def topic_summary(topic_dir: Path) -> dict:
    topic = load_topic(topic_dir)
    files = iter_topic_files(topic_dir)
    total = sum(p.stat().st_size for _r, p in files)
    sources = sum(p.stat().st_size for r, p in files
                  if r.startswith("sources/"))
    return {
        "topic": topic_dir.name,
        "owner_agent": (topic or {}).get("owner_agent"),
        "status": (topic or {}).get("status"),
        "pinned": bool((topic or {}).get("pinned")),
        "legal_class": (topic or {}).get("legal_class"),
        "tags": (topic or {}).get("tags") or [],
        "file_count": len(files),
        "total_bytes": total,
        "sources_bytes": sources,
        "last_touched_at": (topic or {}).get("last_touched_at"),
        "has_extracts": (topic_dir / "extracts.json").is_file(),
        "has_topic_json": topic is not None,
    }


def catalog_rows(root: Path):
    return [topic_summary(p) for p in sorted(root.iterdir())
            if p.is_dir() and not p.name.startswith((".", "_"))]


def cmd_catalog(args) -> int:
    root = Path(args.root).expanduser()
    rows = catalog_rows(root)
    atomic_write_jsonl(root / "index.jsonl", rows)
    lines = ["# research CATALOG", "",
             f"生成: {now_iso()} / 話題数: {len(rows)}", "",
             "| topic | owner | status | pinned | legal | files | bytes | sources bytes | last_touched | extracts | topic.json |",
             "|---|---|---|---|---|---:|---:|---:|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r['topic']} | {r['owner_agent'] or '-'} | {r['status'] or '-'} "
            f"| {r['pinned']} | {r['legal_class'] or '-'} | {r['file_count']} "
            f"| {r['total_bytes']} | {r['sources_bytes']} "
            f"| {r['last_touched_at'] or '-'} "
            f"| {'有' if r['has_extracts'] else '無'} "
            f"| {'有' if r['has_topic_json'] else '**無（警告）**'} |")
    missing = [r["topic"] for r in rows if not r["has_topic_json"]]
    if missing:
        lines += ["", f"警告: topic.jsonが無い話題: {', '.join(missing)}"]
    atomic_write_text(root / "CATALOG.md", "\n".join(lines) + "\n")
    print(json.dumps({"topics": len(rows), "missing_topic_json": missing,
                      "catalog": str(root / "CATALOG.md"),
                      "index": str(root / "index.jsonl")}, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- 状態変更

def _mutate_topic(topic_dir: Path, fn) -> dict:
    topic = require_topic(topic_dir)
    fn(topic)
    topic["last_touched_at"] = now_iso()
    save_topic(topic_dir, topic)
    return topic


def cmd_seal(args) -> int:
    topic = _mutate_topic(Path(args.topic_dir).expanduser(), lambda t: (
        t.update(status="sealed", sealed_at=now_iso())))
    print(json.dumps({"topic": topic["topic"], "status": topic["status"],
                      "sealed_at": topic["sealed_at"]}, ensure_ascii=False))
    return 0


def cmd_unseal(args) -> int:
    def fn(t):
        t.update(status="parked", sealed_at=None)
    topic = _mutate_topic(Path(args.topic_dir).expanduser(), fn)
    print(json.dumps({"topic": topic["topic"], "status": topic["status"]},
                     ensure_ascii=False))
    return 0


def cmd_pin(args) -> int:
    topic = _mutate_topic(Path(args.topic_dir).expanduser(),
                          lambda t: t.update(pinned=True))
    print(json.dumps({"topic": topic["topic"], "pinned": True},
                     ensure_ascii=False))
    return 0


def cmd_unpin(args) -> int:
    topic = _mutate_topic(Path(args.topic_dir).expanduser(),
                          lambda t: t.update(pinned=False))
    print(json.dumps({"topic": topic["topic"], "pinned": False},
                     ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- Box client

class BoxError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _extract_objects(text: str):
    """box-cli出力（入れ子JSON文字列を含む）からdictを再帰収集する。"""
    found = []

    def walk(node):
        if isinstance(node, dict):
            found.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str):
            s = node.strip()
            if s.startswith(("{", "[")):
                try:
                    walk(json.loads(s))
                except ValueError:
                    pass

    try:
        walk(json.loads(text))
    except ValueError:
        pass
    return found


class BoxClient:
    """box-cli経由の最小アダプタ。テストではスタブに差し替える。"""

    def __init__(self, box_cli=None):
        self.box_cli = box_cli or os.environ.get(
            "RESEARCH_ARCHIVE_BOX_CLI", DEFAULT_BOX_CLI)
        self.api_calls = 0
        self._refreshed = False

    def _run_once(self, argv):
        self.api_calls += 1
        proc = subprocess.run([self.box_cli] + argv, capture_output=True,
                              text=True, timeout=300)
        return proc.returncode, proc.stdout, proc.stderr

    def run(self, argv):
        rc, out, err = self._run_once(argv)
        combined = out + err
        if rc != 0 and "429" in combined:
            m = re.search(r"retry[-_ ]?after[\"': ]+(\d+)", combined, re.I)
            wait = int(m.group(1)) if m else 60
            limit = int(os.environ.get("RESEARCH_ARCHIVE_MAX_RETRY_WAIT", "65"))
            if wait > limit:
                raise BoxError(f"Box 429: retry-after {wait}秒が上限{limit}秒超。"
                               "再開可能状態で打ち切る", code=429)
            time.sleep(wait)
            rc, out, err = self._run_once(argv)
            combined = out + err
        if rc != 0 and "401" in combined and not self._refreshed:
            self._refreshed = True
            self._run_once(["refresh"])
            rc, out, err = self._run_once(argv)
            combined = out + err
        if rc != 0:
            code = 412 if "412" in combined else None
            raise BoxError(f"box-cli失敗 rc={rc}: {combined.strip()[:500]}",
                           code=code)
        return out

    def call_tool(self, name, arguments):
        out = self.run(["call-tool", "--name", name,
                        "--arguments-json", json.dumps(arguments)])
        return _extract_objects(out)

    def list_folder(self, folder_id):
        objs = self.call_tool("list_folder_content_by_folder_id",
                              {"folder_id": str(folder_id), "limit": 1000})
        for obj in objs:
            if isinstance(obj.get("entries"), list):
                return [e for e in obj["entries"] if isinstance(e, dict)]
        return []

    def create_folder(self, name, parent_id):
        objs = self.call_tool("create_folder",
                              {"name": name, "parent_folder_id": str(parent_id)})
        for obj in objs:
            if obj.get("type") == "folder" and obj.get("id"):
                return str(obj["id"])
        for obj in objs:
            if obj.get("id") and obj.get("name") == name:
                return str(obj["id"])
        raise BoxError(f"create_folder応答からidが取れない: {name}")

    def file_details(self, file_id):
        objs = self.call_tool("get_file_details",
                              {"file_id": str(file_id),
                               "fields": ["name", "size", "sha1", "etag"]})
        for obj in objs:
            if str(obj.get("id")) == str(file_id) or "sha1" in obj:
                return obj
        return {}

    def upload(self, local_path: Path, name: str, parent_id):
        out = self.run(["upload", "--input", str(local_path),
                        "--name", name, "--parent-folder-id", str(parent_id)])
        return self._file_ref(out, name)

    def upload_version(self, file_id, local_path: Path, name: str, etag=None):
        argv = ["upload-version", "--file-id", str(file_id),
                "--input", str(local_path), "--name", name]
        if etag:
            argv += ["--if-match", str(etag)]
        out = self.run(argv)
        return self._file_ref(out, name, fallback_id=file_id)

    @staticmethod
    def _file_ref(out, name, fallback_id=None):
        for obj in _extract_objects(out):
            if obj.get("id") and (obj.get("name") == name
                                  or obj.get("type") == "file"):
                return {"id": str(obj["id"]), "etag": obj.get("etag"),
                        "sha1": obj.get("sha1"), "size": obj.get("size")}
        if fallback_id:
            return {"id": str(fallback_id), "etag": None,
                    "sha1": None, "size": None}
        raise BoxError(f"upload応答からfile idが取れない: {name}")

    def space_used(self):
        objs = self.call_tool("who_am_i", {})
        for obj in objs:
            if "spaceUsed" in obj:
                return int(obj["spaceUsed"])
        return None

    def resolve_folder(self, parts, create=False):
        """imozuru/<agent>/<topic> 等を辿る。無ければNone（create時は作成）。"""
        folder_id = "0"
        for part in parts:
            entries = self.list_folder(folder_id)
            match = next((e for e in entries
                          if e.get("name") == part
                          and e.get("type") == "folder"), None)
            if match is None:
                if not create:
                    return None
                folder_id = self.create_folder(part, folder_id)
            else:
                folder_id = str(match["id"])
        return folder_id


# ---------------------------------------------------------------- audit/slim

def audit_topics(root: Path, only_topic=None):
    topics = [root / only_topic] if only_topic else \
        sorted(p for p in root.iterdir()
               if p.is_dir() and not p.name.startswith((".", "_")))
    sha_owners: dict[str, list] = {}
    per_topic = []
    for topic_dir in topics:
        summary = topic_summary(topic_dir)
        rows = build_manifest(topic_dir) if topic_dir.is_dir() else []
        for r in rows:
            sha_owners.setdefault(r["sha256"], []).append(
                f"{topic_dir.name}/{r['path']}")
        touched = parse_iso(summary["last_touched_at"])
        age_days = None
        if touched:
            age_days = (datetime.now(timezone.utc)
                        - touched.astimezone(timezone.utc)).days
        per_topic.append({
            **summary,
            "has_manifest": (topic_dir / "manifest.jsonl").is_file(),
            "manifest_rows": len(rows),
            "sha256_missing": sum(1 for r in rows if not r["sha256"]),
            "reacquirable_false": sum(1 for r in rows
                                      if r["reacquirable"] == "false"),
            "reacquirable_unknown": sum(1 for r in rows
                                        if r["reacquirable"] == "unknown"),
            "extracts_uncovered": not summary["has_extracts"],
            "age_days": age_days,
            "slim_estimate_bytes": summary["sources_bytes"],
        })
    duplicates = {sha: paths for sha, paths in sha_owners.items()
                  if len({p.split("/")[0] for p in paths}) > 1}
    return per_topic, duplicates


def render_audit(per_topic, duplicates, box_used) -> str:
    lines = ["# research-archive audit", "", f"生成: {now_iso()}", ""]
    if box_used is None:
        lines.append("Box使用量: 未確認")
    else:
        lines.append(f"Box使用量: {box_used} bytes")
        if box_used > BOX_WARN_BYTES:
            lines.append(f"**警告: Box使用量が8GiB（{BOX_WARN_BYTES} bytes）を"
                         "超えている。seal済み話題のslim検討対象**")
    lines.append("")
    for t in per_topic:
        lines += [
            f"## {t['topic']}",
            f"- owner/status/pinned/legal: {t['owner_agent']} / {t['status']}"
            f" / {t['pinned']} / {t['legal_class']}",
            f"- topic.json: {'有' if t['has_topic_json'] else '**無（欠落）**'}"
            f" / manifest: {'有' if t['has_manifest'] else '**無（欠落）**'}"
            f"（{t['manifest_rows']}行）",
            f"- ファイル数: {t['file_count']} / 総バイト: {t['total_bytes']}"
            f" / sourcesバイト: {t['sources_bytes']}",
            f"- sha256未記録: {t['sha256_missing']}件",
            f"- reacquirable false: {t['reacquirable_false']}件"
            f" / unknown: {t['reacquirable_unknown']}件",
            f"- extracts未カバー: {'警告（extracts.json無し）' if t['extracts_uncovered'] else '無し'}",
            f"- last_touched_at: {t['last_touched_at']}"
            f"（経過 {t['age_days']} 日）",
            f"- slim想定削減バイト（sources分）: {t['slim_estimate_bytes']}",
            "",
        ]
    lines.append(f"他話題とsha256重複: {len(duplicates)}件")
    for sha, paths in sorted(duplicates.items()):
        lines.append(f"- {sha[:12]}…: {', '.join(paths)}")
    return "\n".join(lines) + "\n"


def cmd_audit(args) -> int:
    root = Path(args.root).expanduser()
    box_used = args.box_usage_bytes
    if box_used is None and args.check_box:
        try:
            box_used = BoxClient(args.box_cli).space_used()
        except (BoxError, OSError):
            box_used = None
    per_topic, duplicates = audit_topics(root, args.topic)
    report = render_audit(per_topic, duplicates, box_used)
    if args.output:
        atomic_write_text(Path(args.output).expanduser(), report)
        print(json.dumps({"topics": len(per_topic),
                          "output": args.output}, ensure_ascii=False))
    else:
        print(report)
    return 0


def cmd_slim(args) -> int:
    if not args.dry_run:
        print("エラー: slim実行モードは未実装・無効（--dry-runのみ）",
              file=sys.stderr)
        return 2
    root = Path(args.root).expanduser()
    targets = [Path(args.topic_dir).expanduser()] if args.topic_dir else \
        sorted(p for p in root.iterdir()
               if p.is_dir() and not p.name.startswith((".", "_")))
    candidates = []
    for topic_dir in targets:
        topic = load_topic(topic_dir)
        if not topic or topic.get("status") != "sealed" or topic.get("pinned"):
            continue
        rows = build_manifest(topic_dir)
        sources = [r for r in rows if r["path"].startswith("sources/")]
        candidates.append({
            "topic": topic_dir.name,
            "files": [r["path"] for r in sources],
            "bytes": sum(r["size"] for r in sources),
            "reacquirable_false": sum(1 for r in sources
                                      if r["reacquirable"] == "false"),
            "reacquirable_unknown": sum(1 for r in sources
                                        if r["reacquirable"] == "unknown"),
            "extracts_uncovered": not (topic_dir / "extracts.json").is_file(),
        })
    print(json.dumps({"dry_run": True, "candidates": candidates,
                      "total_bytes": sum(c["bytes"] for c in candidates)},
                     ensure_ascii=False, indent=2))
    return 0


def cmd_purge(args) -> int:
    print("エラー: purgeは未実装・無効（入口のみ）", file=sys.stderr)
    return 2


# ---------------------------------------------------------------- sync

def sync_topic(topic_dir: Path, apply=False, debounce_minutes=5,
               box_cli=None) -> dict:
    topic = require_topic(topic_dir)
    owner = topic.get("owner_agent")
    if not owner:
        raise SystemExit("エラー: owner_agent未設定のため同期できない")
    rows = build_manifest(topic_dir)
    slimmed = set(topic.get("slimmed_files") or [])
    now = time.time()
    held, plan = [], []
    for row in rows:
        rel = row["path"]
        if rel in slimmed:
            plan.append({**row, "action": "skip-slimmed"})
            continue
        mtime = (topic_dir / rel).stat().st_mtime
        if now - mtime < debounce_minutes * 60:
            held.append(rel)
            plan.append({**row, "action": "held-debounce"})
            continue
        plan.append({**row, "action": "upload"})  # Box照合で確定する

    old_rows = {r.get("path"): r
                for r in read_jsonl(topic_dir / "manifest.jsonl")}
    old_manifest_paths = set(old_rows)
    local_missing = sorted(old_manifest_paths
                           - {r["path"] for r in rows} - {None})

    client = BoxClient(box_cli)
    box_path_parts = ["imozuru", owner, topic_dir.name]
    listing_note = None
    folder_cache: dict[tuple, object] = {}

    def folder_id_for(parts, create=False):
        key = tuple(parts)
        if key not in folder_cache or (create and folder_cache[key] is None):
            folder_cache[key] = client.resolve_folder(list(parts),
                                                      create=create)
        return folder_cache[key]

    # Box側一覧との突き合わせ（dry-runでも読み取りのみ）
    box_entries: dict[str, dict] = {}
    try:
        root_folder = folder_id_for(box_path_parts, create=False)
        if root_folder is not None:
            stack = [(root_folder, "")]
            while stack:
                fid, prefix = stack.pop()
                for entry in client.list_folder(fid):
                    rel = f"{prefix}{entry.get('name')}"
                    if entry.get("type") == "folder":
                        stack.append((str(entry["id"]), rel + "/"))
                    else:
                        box_entries[rel] = entry
    except (BoxError, OSError) as exc:
        if apply:
            raise SystemExit(
                f"エラー: Box一覧取得に失敗したためapplyを中止: {exc}")
        listing_note = f"Box一覧取得不可（未確認として全件新規扱い）: {exc}"

    checkpoint_path = topic_dir / ".archive-sync-checkpoint.json"
    checkpoint = {}
    if checkpoint_path.is_file():
        try:
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        except ValueError:
            checkpoint = {}
    done = checkpoint.get("done", {}) if isinstance(checkpoint, dict) else {}

    for item in plan:
        if item["action"] != "upload":
            continue
        rel = item["path"]
        entry = box_entries.get(rel)
        if entry is not None:
            details = {}
            try:
                details = client.file_details(entry["id"])
            except (BoxError, OSError):
                details = {}
            local_sha1 = hash_file(topic_dir / rel, "sha1")
            if (details.get("size") == item["size"]
                    and details.get("sha1") == local_sha1):
                item["action"] = "skip-identical"
                item["box_file_id"] = str(entry["id"])
                item["box_etag"] = details.get("etag", entry.get("etag"))
                item["box_sha1"] = local_sha1
            else:
                item["action"] = "upload-version"
                item["box_file_id"] = str(entry["id"])
                # if-matchには既知（前回同期記録）のetagを渡す。
                # Box側がそれ以降に変わっていれば412で止まる。
                item["box_etag"] = (old_rows.get(rel) or {}).get("box_etag") \
                    or details.get("etag", entry.get("etag"))
        elif done.get(rel, {}).get("sha256") == item["sha256"]:
            item["action"] = "skip-checkpoint"
            item["box_file_id"] = done[rel].get("box_file_id")

    # manifest.jsonl自体も耐久コピーへ同期する（台帳行には含めない）。
    # apply時はBox情報反映後の最終版を上げるため、ここでは計画だけ立てる。
    manifest_path = topic_dir / "manifest.jsonl"
    manifest_entry = box_entries.get("manifest.jsonl")
    manifest_action = "upload-manifest"
    if manifest_entry is not None and manifest_path.is_file():
        details = {}
        try:
            details = client.file_details(manifest_entry["id"])
        except (BoxError, OSError):
            details = {}
        if (details.get("size") == manifest_path.stat().st_size
                and details.get("sha1") == hash_file(manifest_path, "sha1")):
            manifest_action = "skip-identical"
    plan.append({
        "path": "manifest.jsonl",
        "action": manifest_action,
        "size": manifest_path.stat().st_size if manifest_path.is_file() else 0,
        "box_file_id": str(manifest_entry["id"]) if manifest_entry else None,
        "box_etag": manifest_entry.get("etag") if manifest_entry else None,
    })

    uploads = [i for i in plan if i["action"] in ("upload", "upload-version")]
    manifest_uploads = [i for i in plan if i["action"] == "upload-manifest"]
    api_estimate = client.api_calls + len(uploads) \
        + len(manifest_uploads) + 4  # 状態写し・カタログ等
    result = {
        "topic": topic_dir.name,
        "owner_agent": owner,
        "box_path": "/".join(box_path_parts),
        "apply": apply,
        "target_files": len(uploads) + len(manifest_uploads),
        "target_bytes": sum(i["size"] for i in uploads + manifest_uploads),
        "api_call_estimate": api_estimate,
        "held_debounce": held,
        "skip_identical": [i["path"] for i in plan
                           if i["action"] == "skip-identical"],
        "skip_slimmed": [i["path"] for i in plan
                         if i["action"] == "skip-slimmed"],
        "skip_checkpoint": [i["path"] for i in plan
                            if i["action"] == "skip-checkpoint"],
        "local_missing": local_missing,
        "listing_note": listing_note,
        "plan": [{"path": i["path"], "action": i["action"],
                  "size": i["size"]} for i in plan],
    }
    if not apply:
        result["api_calls_made"] = client.api_calls
        return result

    # --- apply（アップロード方向のみ、削除しない） ---
    synced = {}
    try:
        for item in uploads:
            rel = item["path"]
            parent_parts = box_path_parts + list(Path(rel).parent.parts)
            if parent_parts[-1] == ".":
                parent_parts = box_path_parts
            parent_id = folder_id_for(parent_parts, create=True)
            if item["action"] == "upload-version":
                ref = client.upload_version(item["box_file_id"],
                                            topic_dir / rel,
                                            Path(rel).name,
                                            etag=item.get("box_etag"))
            else:
                ref = client.upload(topic_dir / rel, Path(rel).name, parent_id)
            done[rel] = {"sha256": item["sha256"], "box_file_id": ref["id"],
                         "synced_at": now_iso()}
            synced[rel] = ref
            atomic_write_json(checkpoint_path,
                              {"topic": topic_dir.name, "done": done})
        # 状態写しとエージェント別カタログ
        state_folder = folder_id_for(["imozuru", "_state", owner], create=True)
        state_name = f"{topic_dir.name}.topic.json"
        existing_state = next(
            (e for e in client.list_folder(state_folder)
             if e.get("name") == state_name), None)
        if existing_state:
            client.upload_version(existing_state["id"],
                                  topic_dir / "topic.json", state_name,
                                  etag=existing_state.get("etag"))
        else:
            client.upload(topic_dir / "topic.json", state_name, state_folder)
        catalog_folder = folder_id_for(["imozuru", "_catalog"], create=True)
        root = topic_dir.parent
        agent_rows = [r for r in catalog_rows(root)
                      if r.get("owner_agent") == owner]
        tmp_catalog = topic_dir / ".archive-catalog.tmp.jsonl"
        atomic_write_jsonl(tmp_catalog, agent_rows)
        try:
            cat_name = f"{owner}.jsonl"
            existing_cat = next(
                (e for e in client.list_folder(catalog_folder)
                 if e.get("name") == cat_name), None)
            if existing_cat:
                client.upload_version(existing_cat["id"], tmp_catalog,
                                      cat_name, etag=existing_cat.get("etag"))
            else:
                client.upload(tmp_catalog, cat_name, catalog_folder)
        finally:
            tmp_catalog.unlink(missing_ok=True)
    except (BoxError, OSError) as exc:
        atomic_write_json(checkpoint_path,
                          {"topic": topic_dir.name, "done": done})
        result["error"] = str(exc)
        result["conflict"] = getattr(exc, "code", None) == 412
        result["synced"] = sorted(synced)
        result["api_calls_made"] = client.api_calls
        return result

    # manifestへBox情報を反映し、topic.jsonのbox_pathを更新
    by_path = {i["path"]: i for i in plan}
    for row in rows:
        item = by_path.get(row["path"], {})
        ref = synced.get(row["path"])
        if ref:
            row["box_file_id"] = ref["id"]
            row["box_etag"] = ref.get("etag")
            row["box_sha1"] = ref.get("sha1") or hash_file(
                topic_dir / row["path"], "sha1")
            row["synced_at"] = done[row["path"]]["synced_at"]
        elif item.get("action") == "skip-identical":
            row["box_file_id"] = item.get("box_file_id")
            row["box_etag"] = item.get("box_etag")
            row["box_sha1"] = item.get("box_sha1")
            row["synced_at"] = row.get("synced_at") or now_iso()
    atomic_write_jsonl(topic_dir / "manifest.jsonl", rows)
    topic["box_path"] = "/".join(box_path_parts)
    topic["last_touched_at"] = now_iso()
    save_topic(topic_dir, topic)
    if manifest_uploads:
        try:
            item = manifest_uploads[0]
            if item.get("box_file_id"):
                client.upload_version(item["box_file_id"], manifest_path,
                                      "manifest.jsonl",
                                      etag=item.get("box_etag"))
            else:
                root_id = folder_id_for(box_path_parts, create=True)
                client.upload(manifest_path, "manifest.jsonl", root_id)
            synced["manifest.jsonl"] = {"id": item.get("box_file_id")}
        except (BoxError, OSError) as exc:
            result["error"] = f"manifest.jsonl同期失敗: {exc}"
            result["conflict"] = getattr(exc, "code", None) == 412
            result["synced"] = sorted(synced)
            result["api_calls_made"] = client.api_calls
            return result
    result["synced"] = sorted(synced)
    result["api_calls_made"] = client.api_calls
    return result


def render_sync(result: dict) -> str:
    lines = [
        "# research-archive Box同期レポート",
        "",
        f"- topic: {result['topic']} / owner: {result['owner_agent']}",
        f"- Boxパス: {result['box_path']}",
        f"- モード: {'apply' if result['apply'] else 'dry-run（Boxへ何も作らない）'}",
        f"- 対象ファイル数: {result['target_files']}",
        f"- 総バイト数: {result['target_bytes']}",
        f"- API呼び出し見積もり: {result['api_call_estimate']}"
        f"（実呼び出し: {result.get('api_calls_made', '-')}）",
        f"- debounce保留: {len(result['held_debounce'])}件"
        f" {result['held_debounce']}",
        f"- 同一スキップ: {len(result['skip_identical'])}件",
        f"- slimmed抑止: {len(result['skip_slimmed'])}件",
        f"- ローカル欠落（削除しない）: {result['local_missing']}",
    ]
    if result.get("listing_note"):
        lines.append(f"- 注意: {result['listing_note']}")
    if result.get("error"):
        lines.append(f"- エラー: {result['error']}")
    lines += ["", "| path | action | size |", "|---|---|---:|"]
    for p in result["plan"]:
        lines.append(f"| {p['path']} | {p['action']} | {p['size']} |")
    return "\n".join(lines) + "\n"


def cmd_sync(args) -> int:
    topic_dir = Path(args.topic_dir).expanduser()
    result = sync_topic(topic_dir, apply=args.apply,
                        debounce_minutes=args.debounce_minutes,
                        box_cli=args.box_cli)
    report = render_sync(result)
    if args.report_output:
        atomic_write_text(Path(args.report_output).expanduser(), report)
    print(report)
    print(json.dumps({k: result[k] for k in
                      ("topic", "apply", "target_files", "target_bytes",
                       "api_call_estimate")}, ensure_ascii=False))
    if result.get("error"):
        return 3 if result.get("conflict") else 1
    return 0


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="archive.py",
                                 description="research-archive CLI")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="新規話題のtopic.json/manifest骨格を作る")
    p.add_argument("topic_dir")
    p.add_argument("--owner-agent")
    p.add_argument("--status", default="active", choices=STATUSES)
    p.add_argument("--legal-class", default="unknown", choices=LEGAL_CLASSES)
    p.add_argument("--tags", default="")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("log-fetch", help="取得時情報をarchive-logへ追記")
    p.add_argument("topic_dir")
    p.add_argument("--url", required=True)
    p.add_argument("--path", required=True, help="保存先相対パス")
    p.add_argument("--final-url")
    p.add_argument("--fetched-at")
    p.add_argument("--status-code", type=int)
    p.add_argument("--content-type")
    p.add_argument("--license-or-login", default="unknown",
                   choices=LICENSE_OR_LOGIN)
    p.add_argument("--reacquirable", default="unknown", choices=REACQUIRABLE)
    p.add_argument("--via")
    p.set_defaults(fn=cmd_log_fetch)

    p = sub.add_parser("manifest", help="manifest.jsonlを再生成")
    p.add_argument("topic_dir")
    p.set_defaults(fn=cmd_manifest)

    p = sub.add_parser("backfill", help="既存話題へtopic.json/manifestを生成")
    p.add_argument("root")
    p.add_argument("--owner-agent")
    p.add_argument("--topic")
    p.set_defaults(fn=cmd_backfill)

    p = sub.add_parser("catalog", help="CATALOG.md/index.jsonlを生成")
    p.add_argument("root")
    p.set_defaults(fn=cmd_catalog)

    for name, fn, help_text in (
            ("seal", cmd_seal, "sealedにする（ファイルは消さない）"),
            ("unseal", cmd_unseal, "sealed→parkedに戻す"),
            ("pin", cmd_pin, "pinnedにする（slim候補から除外）"),
            ("unpin", cmd_unpin, "pinnedを外す")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("topic_dir")
        p.set_defaults(fn=fn)

    p = sub.add_parser("audit", help="auditレポートを出す")
    p.add_argument("topic", nargs="?")
    p.add_argument("--root", default=str(Path.home() / "research"))
    p.add_argument("--output")
    p.add_argument("--box-usage-bytes", type=int)
    p.add_argument("--check-box", action="store_true",
                   help="box-cliで使用量を取得する")
    p.add_argument("--box-cli")
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("slim", help="slim候補のdry-run（実行は無効）")
    p.add_argument("topic_dir", nargs="?")
    p.add_argument("--root", default=str(Path.home() / "research"))
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_slim)

    p = sub.add_parser("purge", help="未実装・無効（入口のみ）")
    p.add_argument("topic_dir", nargs="?")
    p.set_defaults(fn=cmd_purge)

    p = sub.add_parser("sync", help="Boxへ差分同期（既定dry-run）")
    p.add_argument("topic_dir")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--debounce-minutes", type=float, default=5)
    p.add_argument("--box-cli",
                   help="既定は環境変数RESEARCH_ARCHIVE_BOX_CLIかbox-cli")
    p.add_argument("--report-output")
    p.set_defaults(fn=cmd_sync)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
