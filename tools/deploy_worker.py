#!/usr/bin/env python3
"""Workers（Cloudflare）のセットアップ・デプロイ補助。

実アカウント ID・D1/KV ID・secret は repo に書かない。--d1-id / --kv-id /
--admin-token-file を渡し、一時 workdir に実 ID 入り wrangler.toml を
生成して wrangler を実行する。既定は dry-run（コマンド計画の表示のみ）で、
--apply 指定時だけ実際に実行する。token の値・hash は出力しない。

デプロイ状態の判別: workers/src/version.js の WORKER_VERSION がコード版の
単一正本で、/v1/health の version に出る。--apply 成功時は repo 外の
デプロイ記録（既定 ~/.local/state/brainstitch/deploy-log.jsonl、
--deploy-log で変更可）に日時・commit・version・worker 名を 1 行追記する。
dirty な worktree からの --apply は、記録の commit が実デプロイ内容を
表さなくなるため既定で拒否する（--allow-dirty で明示許可、記録に残る）。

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
import os
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

D1_PLACEHOLDER = "REPLACE_WITH_D1_DATABASE_ID"
KV_PLACEHOLDER = "REPLACE_WITH_KV_NAMESPACE_ID"
_ID_RE = re.compile(r"^[0-9a-fA-F-]{16,64}$")
_VERSION_RE = re.compile(
    r'export const WORKER_VERSION\s*=\s*"(\d+\.\d+\.\d+)"')


def read_worker_version(repo: Path) -> str:
    """workers/src/version.js から WORKER_VERSION を読む（単一正本）。"""
    path = Path(repo) / "workers" / "src" / "version.js"
    match = _VERSION_RE.search(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"WORKER_VERSION not found in {path}")
    return match.group(1)


def git_state(repo: Path) -> dict:
    """repo の HEAD commit と dirty 状態。git が無ければ commit=None。"""
    def _git(*args: str) -> str | None:
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo), *args],
                capture_output=True, text=True, timeout=30)
        except OSError:
            return None
        return proc.stdout.strip() if proc.returncode == 0 else None
    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain")
    return {"commit": commit or None,
            "dirty": bool(status) if status is not None else None}


def default_deploy_log() -> Path:
    """デプロイ記録の既定パス（repo 外。実 ID・secret は記録しない）。"""
    override = os.environ.get("BRAINSTITCH_DEPLOY_LOG")
    if override:
        return Path(override).expanduser()
    state = os.environ.get("XDG_STATE_HOME")
    base = Path(state).expanduser() if state else Path.home() / ".local" / "state"
    return base / "brainstitch" / "deploy-log.jsonl"


def append_deploy_record(log_path: Path, record: dict) -> dict:
    """デプロイ記録を JSONL で 1 行追記する（冪等ではなく履歴として残す）。"""
    log_path = Path(log_path).expanduser()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    try:
        log_path.chmod(0o600)
    except OSError:
        pass
    return record


def _deploy_record(action: str, worker_name: str, staging: bool,
                   version: str | None, state: dict) -> dict:
    return {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "action": action,
        "worker": worker_name,
        "staging": staging,
        "version": version,
        "commit": state.get("commit"),
        "dirty": state.get("dirty"),
    }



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
           staging: bool = False, deploy_log: Path | None = None,
           allow_dirty: bool = False) -> dict:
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
    version = read_worker_version(repo)
    state = git_state(repo)
    log_path = Path(deploy_log).expanduser() if deploy_log else default_deploy_log()
    if apply and state["dirty"] and not allow_dirty:
        raise ValueError(
            "worktree is dirty; commit first or pass --allow-dirty "
            "(deploy record would not identify the deployed code)")
    if not apply:
        commands = plan_commands(Path("<workdir>"), schema_path, db_name)
        return {
            "apply": False, "worker": worker_name,
            "database": db_name, "version": version,
            "commit": state["commit"], "dirty": state["dirty"],
            "deploy_log": str(log_path),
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
        result = {"apply": True, "workdir": str(workdir),
                  "worker": worker_name, "deployed": True,
                  "version": version, "commit": state["commit"],
                  "dirty": state["dirty"], "deploy_log": str(log_path)}
        # デプロイ自体は成功済み。記録失敗で失敗扱いにせず警告として返す
        # （health の version と手元の version.js で事後判別は可能）。
        try:
            result["deploy_record"] = append_deploy_record(
                log_path,
                _deploy_record("deploy", worker_name, staging, version, state))
        except OSError as exc:
            result["deploy_record_error"] = str(exc)
        return result
    finally:
        if own_tmp is not None:
            own_tmp.cleanup()


def rollback(repo: Path, d1_id: str, kv_id: str, apply: bool = False,
             wrangler_bin: str = "wrangler", workdir: Path | None = None,
             timeout: int = 300, staging: bool = False,
             deploy_log: Path | None = None) -> dict:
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
    state = git_state(repo)
    log_path = Path(deploy_log).expanduser() if deploy_log else default_deploy_log()
    if not apply:
        return {"apply": False, "worker": worker_name,
                "command": [wrangler_bin, "rollback", "--yes",
                            "-c", "<workdir>/wrangler.toml"],
                "deploy_log": str(log_path),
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
        result = {"apply": True, "worker": worker_name,
                  "rolled_back": True, "deploy_log": str(log_path)}
        # rollback 先の version はここでは分からない（version=None で記録し、
        # /v1/health の version で事後確認する）。
        try:
            result["deploy_record"] = append_deploy_record(
                log_path,
                _deploy_record("rollback", worker_name, staging, None, state))
        except OSError as exc:
            result["deploy_record_error"] = str(exc)
        return result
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
    ap.add_argument("--deploy-log", type=Path, default=None,
                    help="デプロイ記録 JSONL のパス（既定: repo 外の "
                         "~/.local/state/brainstitch/deploy-log.jsonl）")
    ap.add_argument("--allow-dirty", action="store_true",
                    help="dirty な worktree からの --apply を許可する"
                         "（記録に dirty=true が残る）")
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
                          timeout=args.timeout, staging=args.staging,
                          deploy_log=args.deploy_log)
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
                        timeout=args.timeout, staging=args.staging,
                        deploy_log=args.deploy_log,
                        allow_dirty=args.allow_dirty)
    except (ValueError, RuntimeError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False),
              file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
