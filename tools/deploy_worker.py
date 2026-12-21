#!/usr/bin/env python3
"""Workers（Cloudflare）のセットアップ・デプロイ補助。

実アカウント ID・D1/KV ID・secret は repo に書かない。--d1-id / --kv-id /
--admin-token-file を渡し、一時 workdir に実 ID 入り wrangler.toml を
生成して wrangler を実行する。既定は dry-run（コマンド計画の表示のみ）で、
--apply 指定時だけ実際に実行する。token の値・hash は出力しない。

使い方:
  python3 tools/deploy_worker.py --d1-id ID --kv-id ID \
      --admin-token-file ~/.config/brainstitch/admin.token
  python3 tools/deploy_worker.py ... --apply
  # 事前に D1/KV を作る場合:
  python3 tools/deploy_worker.py --provision-d1 brainstitch-sync \
      --provision-kv brainstitch-desired
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

D1_PLACEHOLDER = "REPLACE_WITH_D1_DATABASE_ID"
KV_PLACEHOLDER = "REPLACE_WITH_KV_NAMESPACE_ID"
_ID_RE = re.compile(r"^[0-9a-fA-F-]{16,64}$")


def read_admin_hash(token_file: Path) -> str:
    path = Path(token_file).expanduser()
    if not path.is_file():
        raise ValueError(f"admin token file not found: {path}")
    token = path.read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError(f"admin token file is empty: {path}")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def render_wrangler_toml(text: str, d1_id: str, kv_id: str,
                         worker_name: str | None = None) -> str:
    if not _ID_RE.match(d1_id or "") or not _ID_RE.match(kv_id or ""):
        raise ValueError("d1_id / kv_id must be UUID-like hex ids")
    if D1_PLACEHOLDER not in text or KV_PLACEHOLDER not in text:
        raise ValueError("wrangler.toml placeholders not found")
    out = text.replace(D1_PLACEHOLDER, d1_id).replace(KV_PLACEHOLDER, kv_id)
    if "preview_urls" not in out:
        lines = out.splitlines()
        idx = next((i for i, l in enumerate(lines)
                    if l.lstrip().startswith("[")), len(lines))
        lines.insert(idx, "preview_urls = false")
        out = "\n".join(lines) + "\n"
    if D1_PLACEHOLDER in out or KV_PLACEHOLDER in out:
        raise ValueError("placeholder still remains after substitution")
    if worker_name is not None:
        if not re.match(r"^[a-z0-9][a-z0-9-]{0,62}$", worker_name):
            raise ValueError(f"invalid worker name: {worker_name!r}")
        out, count = re.subn(
            r'(?m)^name\s*=\s*"[^"]*"', f'name = "{worker_name}"',
            out, count=1)
        if count != 1:
            raise ValueError("worker name line not found in wrangler.toml")
    return out


def plan_commands(workdir: Path, schema_path: Path, db_name: str) -> list[dict]:
    config = str(workdir / "wrangler.toml")
    return [
        {"cmd": ["wrangler", "d1", "execute", db_name, "--remote",
                 f"--file={schema_path}", "-c", config],
         "stdin": None, "label": "apply D1 schema"},
        {"cmd": ["wrangler", "secret", "put", "ADMIN_TOKEN_SHA256",
                 "-c", config],
         "stdin": "<SHA256_HEX_OF_ADMIN_TOKEN>", "label": "set admin secret"},
        {"cmd": ["wrangler", "deploy", "-c", config],
         "stdin": None, "label": "deploy worker"},
    ]


def _run(cmd: list[str], stdin_text: str | None, timeout: int,
         cwd: Path | None = None) -> str:
    proc = subprocess.run(cmd, input=stdin_text, capture_output=True,
                          text=True, timeout=timeout, cwd=cwd)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()[-400:]
        raise RuntimeError(f"command failed: {' '.join(cmd[:3])}: {detail}")
    return proc.stdout


def deploy(repo: Path, d1_id: str, kv_id: str, admin_token_file: Path,
           apply: bool = False, wrangler_bin: str = "wrangler",
           workdir: Path | None = None, timeout: int = 300,
           staging: bool = False) -> dict:
    repo = Path(repo)
    workers = repo / "workers"
    source_toml = (workers / "wrangler.toml").read_text(encoding="utf-8")
    base_name = re.search(r'(?m)^name\s*=\s*"([^"]+)"', source_toml)
    worker_name = base_name.group(1) if base_name else "brainstitch-sync"
    if staging:
        worker_name = f"{worker_name}-staging"
    toml_text = render_wrangler_toml(source_toml, d1_id, kv_id,
                                     worker_name=worker_name)
    admin_hash = read_admin_hash(admin_token_file)
    db_name = "brainstitch-sync"
    match = re.search(r"database_name\s*=\s*\"([^\"]+)\"", toml_text)
    if match:
        db_name = match.group(1)

    schema_path = (workers / "schema.sql").resolve()
    if not apply:
        commands = plan_commands(Path("<workdir>"), schema_path, db_name)
        return {
            "apply": False, "worker": worker_name,
            "database": db_name,
            "commands": [
                {"cmd": [wrangler_bin] + c["cmd"][1:],
                 "label": c["label"], "stdin": c["stdin"]}
                for c in commands
            ],
            "note": "dry-run; --apply で実行（実 ID・secret は出力しない）",
        }
    own_tmp = None
    if workdir is None:
        own_tmp = tempfile.TemporaryDirectory()
        workdir = Path(own_tmp.name) / "workers"
    workdir = Path(workdir)
    if workdir.exists():
        shutil.rmtree(workdir)
    try:
        shutil.copytree(workers, workdir)
        (workdir / "wrangler.toml").write_text(toml_text, encoding="utf-8")
        commands = plan_commands(workdir, schema_path, db_name)
        for c in commands:
            cmd = [wrangler_bin] + c["cmd"][1:]
            stdin_text = admin_hash + "\n" if c["stdin"] else None
            _run(cmd, stdin_text, timeout, cwd=workdir)
        return {"apply": True, "workdir": str(workdir),
                "worker": worker_name, "deployed": True}
    finally:
        if own_tmp is not None:
            own_tmp.cleanup()


def rollback(repo: Path, d1_id: str, kv_id: str, apply: bool = False,
             wrangler_bin: str = "wrangler", workdir: Path | None = None,
             timeout: int = 300, staging: bool = False) -> dict:
    """前バージョンへ rollback（wrangler rollback）。既定は dry-run。"""
    repo = Path(repo)
    workers = repo / "workers"
    source_toml = (workers / "wrangler.toml").read_text(encoding="utf-8")
    base_name = re.search(r'(?m)^name\s*=\s*"([^"]+)"', source_toml)
    worker_name = base_name.group(1) if base_name else "brainstitch-sync"
    if staging:
        worker_name = f"{worker_name}-staging"
    toml_text = render_wrangler_toml(source_toml, d1_id, kv_id,
                                     worker_name=worker_name)
    if not apply:
        return {"apply": False, "worker": worker_name,
                "command": [wrangler_bin, "rollback", "--yes",
                            "-c", "<workdir>/wrangler.toml"],
                "note": "dry-run; --apply で実行"}
    own_tmp = None
    if workdir is None:
        own_tmp = tempfile.TemporaryDirectory()
        workdir = Path(own_tmp.name) / "workers"
    workdir = Path(workdir)
    if workdir.exists():
        shutil.rmtree(workdir)
    try:
        shutil.copytree(workers, workdir)
        (workdir / "wrangler.toml").write_text(toml_text, encoding="utf-8")
        _run([wrangler_bin, "rollback", "--yes",
              "-c", str(workdir / "wrangler.toml")], None, timeout,
             cwd=workdir)
        return {"apply": True, "worker": worker_name, "rolled_back": True}
    finally:
        if own_tmp is not None:
            own_tmp.cleanup()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Cloudflare Workers deploy 補助")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--d1-id", default="")
    ap.add_argument("--kv-id", default="")
    ap.add_argument("--admin-token-file", type=Path, default=None)
    ap.add_argument("--wrangler-bin", default="wrangler")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--staging", action="store_true",
                    help="staging worker（<name>-staging）を対象にする")
    ap.add_argument("--rollback", action="store_true",
                    help="前バージョンへ rollback する")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--provision-d1", default=None,
                    help="D1 database 名を作成（wrangler d1 create）")
    ap.add_argument("--provision-kv", default=None,
                    help="KV namespace 名を作成（wrangler kv namespace create）")
    args = ap.parse_args(argv)

    if args.provision_d1 or args.provision_kv:
        try:
            if not args.apply:
                cmds = []
                if args.provision_d1:
                    cmds.append(["wrangler", "d1", "create",
                                 args.provision_d1])
                if args.provision_kv:
                    cmds.append(["wrangler", "kv", "namespace", "create",
                                 args.provision_kv])
                print(json.dumps({"apply": False, "commands": cmds},
                                 ensure_ascii=False, indent=2))
                return 0
            outputs = []
            if args.provision_d1:
                outputs.append(_run(["wrangler", "d1", "create",
                                     args.provision_d1], None, args.timeout))
            if args.provision_kv:
                outputs.append(_run(["wrangler", "kv", "namespace", "create",
                                     args.provision_kv], None, args.timeout))
        except RuntimeError as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        print(json.dumps({"provisioned": True,
                          "output": "".join(outputs)[-4000:]},
                         ensure_ascii=False))
        return 0

    if args.rollback:
        missing_rb = [name for name, val in (("--d1-id", args.d1_id),
                                             ("--kv-id", args.kv_id))
                      if not val]
        if missing_rb:
            print(json.dumps({"error": f"missing {', '.join(missing_rb)}"},
                             ensure_ascii=False), file=sys.stderr)
            return 2
        try:
            rb = rollback(Path(args.repo), args.d1_id, args.kv_id,
                          apply=args.apply, wrangler_bin=args.wrangler_bin,
                          timeout=args.timeout, staging=args.staging)
        except (ValueError, RuntimeError, OSError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 1
        print(json.dumps(rb, ensure_ascii=False, indent=2))
        return 0
    missing = [name for name, val in (("--d1-id", args.d1_id),
                                      ("--kv-id", args.kv_id),
                                      ("--admin-token-file",
                                       args.admin_token_file))
               if not val]
    if missing:
        print(json.dumps({"error": f"missing {', '.join(missing)}"},
                         ensure_ascii=False), file=sys.stderr)
        return 2
    try:
        result = deploy(Path(args.repo), args.d1_id, args.kv_id,
                        args.admin_token_file, apply=args.apply,
                        wrangler_bin=args.wrangler_bin,
                        timeout=args.timeout, staging=args.staging)
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
