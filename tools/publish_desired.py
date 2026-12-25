#!/usr/bin/env python3
"""desired state を生成し、ローカル desired/ と Cloudflare KV へ配布する。

決定論・冪等。既定はローカルファイル書き出しのみ、--kv で wrangler 経由
KV（key: desired:<agent>）へも投入する。秘密は扱わない（desired は hash 一覧）。

使い方:
  python3 tools/publish_desired.py --repo . --all
  python3 tools/publish_desired.py --repo . --all --kv \
      --wrangler-config /path/to/wrangler.toml
  python3 tools/publish_desired.py --repo . --agent example-agent --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write  # noqa: E402
import desired_state  # noqa: E402

DEFAULT_OUT_DIR = "desired"
# prune 直前に別の publish が put したばかりの blob を消さない猶予（秒）。
DEFAULT_BLOB_GRACE_SEC = 3600


def discover_agents(repo: Path) -> list[str]:
    base = Path(repo) / "agents"
    if not base.is_dir():
        return []
    return sorted(
        p.name for p in base.iterdir()
        if p.is_dir() and not p.name.startswith(".")
        and desired_state.AGENT_RE.match(p.name))


def _kv_run(args: list[str], wrangler_config: Path, timeout: int) -> str:
    cmd = ["wrangler", "kv", *args, "-c", str(wrangler_config)]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout,
                          cwd=Path(wrangler_config).parent)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()[-300:]
        raise RuntimeError(f"wrangler kv {' '.join(args[:2])} failed: {detail}")
    return proc.stdout


def _kv_put_key(key: str, text: str, wrangler_config: Path,
                binding: str, timeout: int = 120,
                metadata: dict | None = None) -> None:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False, encoding="utf-8") as fh:
            fh.write(text)
            tmp = Path(fh.name)
        args = ["key", "put", key, "--path", str(tmp), "--binding", binding,
                "--remote"]
        if metadata is not None:
            args += ["--metadata", json.dumps(metadata, ensure_ascii=False)]
        _kv_run(args, wrangler_config, timeout)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _kv_list_entries(prefix: str, wrangler_config: Path, binding: str,
                     timeout: int = 120) -> list[dict]:
    """prefix 配下の key 名と metadata を返す（wrangler の JSON 出力）。"""
    out = _kv_run(["key", "list", "--prefix", prefix, "--binding", binding,
                   "--remote"], wrangler_config, timeout)
    try:
        rows = json.loads(out)
    except ValueError:
        return []
    entries = []
    for r in rows:
        if isinstance(r, str):
            entries.append({"name": r, "metadata": None})
        elif isinstance(r, dict) and r.get("name"):
            entries.append({"name": r["name"], "metadata": r.get("metadata")})
    return entries


def _blob_created_at(metadata) -> float | None:
    """KV metadata の created_at（epoch 秒）。無ければ None。"""
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError:
            return None
    if not isinstance(metadata, dict):
        return None
    value = metadata.get("created_at")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _kv_delete_key(key: str, wrangler_config: Path, binding: str,
                   timeout: int = 120) -> None:
    _kv_run(["key", "delete", key, "--binding", binding, "--remote"],
            wrangler_config, timeout)


def _kv_put(agent: str, text: str, wrangler_config: Path,
            binding: str, timeout: int = 120,
            blobs: bool = False) -> str | None:
    """KV へ投入。blobs=True は content-addressable blob + ポインタ形式。"""
    if not blobs:
        _kv_put_key(f"desired:{agent}", text, wrangler_config, binding,
                    timeout)
        return None
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    _kv_put_key(f"desired-blob:{digest}", text, wrangler_config, binding,
                timeout, metadata={"created_at": int(time.time())})
    pointer = json.dumps({"$blob": digest}) + "\n"
    _kv_put_key(f"desired:{agent}", pointer, wrangler_config, binding,
                timeout)
    return digest


def publish(repo: Path, agents: list[str], out_dir: Path | None = None,
            kv: bool = False, wrangler_config: Path | None = None,
            dry_run: bool = False, render: bool = True,
            kv_binding: str = "DESIRED_KV", kv_blobs: bool = False,
            allow_dirty: bool = False, prune_blobs: bool = False,
            prune_grace_sec: int = DEFAULT_BLOB_GRACE_SEC) -> dict:
    repo = Path(repo)
    if not agents:
        return {"agents": [], "note": "no agents under agents/"}
    if kv and not dry_run and wrangler_config is None:
        raise ValueError("--kv requires --wrangler-config (real put)")
    if prune_blobs and not kv_blobs:
        raise ValueError("--prune-blobs requires --kv-blobs")
    if prune_blobs and not kv:
        raise ValueError("--prune-blobs requires --kv")
    if prune_blobs and set(agents) != set(discover_agents(repo)):
        raise ValueError(
            "--prune-blobs requires all agents under agents/ "
            "(partial prune would delete other agents' blobs)")
    results = []
    used_blobs: set[str] = set()
    for agent in agents:
        state = desired_state.build_desired_state(
            repo, agent, render_build=render)
        if state.get("dirty") and not allow_dirty:
            raise ValueError(
                f"worktree is dirty for {agent}; commit first or use --allow-dirty")
        text = json.dumps(state, ensure_ascii=False, indent=1) + "\n"
        actions = []
        if out_dir is not None:
            path = Path(out_dir) / f"{agent}.json"
            if dry_run:
                actions.append({"action": "local", "path": str(path),
                                "dry_run": True})
            else:
                atomic_write(path, text.encode())
                actions.append({"action": "local", "path": str(path)})
        if kv:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest() \
                if kv_blobs else None
            if kv_blobs and digest:
                used_blobs.add(digest)
            if dry_run or wrangler_config is None:
                if kv_blobs:
                    actions.append({"action": "kv-blob",
                                    "key": f"desired-blob:{digest}",
                                    "dry_run": dry_run})
                    actions.append({"action": "kv-pointer",
                                    "key": f"desired:{agent}",
                                    "blob": digest, "dry_run": dry_run})
                else:
                    actions.append({"action": "kv", "key": f"desired:{agent}",
                                    "dry_run": dry_run})
            else:
                digest = _kv_put(agent, text, wrangler_config, kv_binding,
                                 blobs=kv_blobs)
                if kv_blobs:
                    actions.append({"action": "kv-blob",
                                    "key": f"desired-blob:{digest}"})
                    actions.append({"action": "kv-pointer",
                                    "key": f"desired:{agent}",
                                    "blob": digest})
                else:
                    actions.append({"action": "kv", "key": f"desired:{agent}"})
        results.append({
            "agent": agent, "commit": state["commit"],
            "dirty": state["dirty"], "hooks": len(state["hooks"]),
            "scripts": len(state["scripts"]),
            "core_files": len(state["core_files"]), "actions": actions,
        })
    out = {"agents": results}
    if prune_blobs:
        if dry_run or wrangler_config is None:
            out["gc"] = {"dry_run": True, "candidates": sorted(used_blobs)}
        else:
            entries = _kv_list_entries("desired-blob:", wrangler_config,
                                       kv_binding)
            now = time.time()
            removed, kept_recent, kept_used = [], [], []
            for entry in entries:
                key = entry["name"]
                sha = key.split(":", 1)[1] if ":" in key else ""
                if not sha:
                    continue
                if sha in used_blobs:
                    kept_used.append(key)
                    continue
                # 直前に別 publish が put した blob を消さない（pointer 孤立防止）
                created = _blob_created_at(entry.get("metadata"))
                if (created is not None and prune_grace_sec > 0
                        and now - created < prune_grace_sec):
                    kept_recent.append(key)
                    continue
                _kv_delete_key(key, wrangler_config, kv_binding)
                removed.append(key)
            out["gc"] = {"removed": removed, "kept_recent": kept_recent,
                         "kept_used": sorted(kept_used)}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="desired state 生成・KV 配布")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", action="append", default=[],
                    help="対象 agent（複数可）")
    ap.add_argument("--all", action="store_true",
                    help="repo/agents/* をすべて対象にする")
    ap.add_argument("--out-dir", default=None,
                    help=f"ローカル出力先（既定: <repo>/{DEFAULT_OUT_DIR}）")
    ap.add_argument("--no-local", action="store_true",
                    help="ローカルファイルへ書かない")
    ap.add_argument("--kv", action="store_true",
                    help="Cloudflare KV へ wrangler で投入する")
    ap.add_argument("--wrangler-config", default=None,
                    help="実 ID 入り wrangler.toml（repo 外・commit しない）")
    ap.add_argument("--kv-binding", default="DESIRED_KV")
    ap.add_argument("--kv-blobs", action="store_true",
                    help="content-addressable blob + ポインタ形式で投入")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="dirty worktree でも配布する（既定は拒否）")
    ap.add_argument("--prune-blobs", action="store_true",
                    help="--kv-blobs で参照されない blob を削除（要 --all）")
    ap.add_argument("--prune-grace-sec", type=int,
                    default=DEFAULT_BLOB_GRACE_SEC,
                    help="prune で残す新規 blob の猶予秒数（metadata.created_at 基準）")
    args = ap.parse_args(argv)

    repo = Path(args.repo)
    agents = list(args.agent)
    if args.all:
        agents += discover_agents(repo)
    agents = sorted(dict.fromkeys(agents))
    if args.all and not agents:
        print(json.dumps({"error": "no agents under agents/"},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    if args.prune_blobs and (not args.all or not args.kv_blobs or not args.kv):
        print(json.dumps(
            {"error": "--prune-blobs requires --all --kv --kv-blobs"},
            ensure_ascii=False), file=sys.stderr)
        return 1
    out_dir = None if args.no_local else Path(
        args.out_dir if args.out_dir is not None else repo / DEFAULT_OUT_DIR)
    config = Path(args.wrangler_config) if args.wrangler_config else None
    try:
        result = publish(repo, agents, out_dir=out_dir, kv=args.kv,
                         wrangler_config=config, dry_run=args.dry_run,
                         render=not args.no_render, kv_binding=args.kv_binding,
                         kv_blobs=args.kv_blobs, allow_dirty=args.allow_dirty,
                         prune_blobs=args.prune_blobs,
                         prune_grace_sec=args.prune_grace_sec)
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
