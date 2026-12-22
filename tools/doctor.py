#!/usr/bin/env python3
"""repo / instance の健康診断（doctor）。

外部ネットワーク・write は行わず、次を決定論的に確認する:
- 必須ファイル（config/hooks.yaml, ownership.yaml, tools/validate.py 等）
- hook 正本と生成物の一致（tools/hooks_config.py）
- hook 正本と実登録（~/hooks/definitions/*.json）の乖離（warn。
  再登録はしない。delivery 先・prompt 本文は出力しない）
- validate（repo-only）と secret scan
- Python 依存（yaml 必須 / cryptography は App 経路のため warn）
- instance 設定（config/brain.yaml / hosts.yaml）と agent 骨格（任意）

exit: 0=error なし / 1=error あり。warning は失敗にしない。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import check_skeleton  # noqa: E402
import client  # noqa: E402
import hooks_config  # noqa: E402
import scan_secrets  # noqa: E402
from validate import validate_repo  # noqa: E402

REQUIRED_FILES = (
    "config/hooks.yaml",
    "ownership.yaml",
    "tools/validate.py",
    "tools-dist/hooks",
)


def _import_ok(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def _counts(rows: list[dict]) -> dict:
    out = {"ok": 0, "warn": 0, "error": 0}
    for r in rows:
        out[r["level"]] = out.get(r["level"], 0) + 1
    return out


def _prompt_matches(template: str, actual: object,
                    agent: str | None) -> bool:
    """実登録 prompt が正本 wake_prompt と一致するか。

    agent 名が分かれば {agent} を置換して厳密比較する。不明な場合は
    {agent} をワイルドカードとして前後一致で見る（旧短文版のような
    全文差し替えは不一致になる）。
    """
    if not isinstance(actual, str):
        return False
    if agent:
        return actual == template.replace("{agent}", agent)
    parts = template.split("{agent}")
    if len(parts) == 1:
        return actual == template
    if not actual.startswith(parts[0]) or not actual.endswith(parts[-1]):
        return False
    pos = len(parts[0])
    for mid in parts[1:-1]:
        idx = actual.find(mid, pos)
        if idx < 0:
            return False
        pos = idx + len(mid)
    return pos <= len(actual) - len(parts[-1])


def hook_registration_rows(repo: Path, agent: str | None = None,
                           hooks_dir: Path | None = None) -> list[dict]:
    """config/hooks.yaml 正本と実登録 definitions の差分を warn 行で返す。

    hooks_dir 省略時は ~/hooks を見る。definitions が無い環境
    （公開 clone の CI 等）では未検証として warn 1 行だけ出す。
    prompt 本文・delivery 先は出さず、長さと hash 先頭だけを示す。
    """
    repo = Path(repo)
    base = Path(hooks_dir).expanduser() if hooks_dir else Path.home() / "hooks"
    defs_dir = base / "definitions"
    rows: list[dict] = []

    def add(level: str, name: str, detail: str = "") -> None:
        rows.append({"level": level, "name": name, "detail": detail})

    hooks, errors = hooks_config.load_hooks(repo)
    if errors:
        return rows  # 正本自体の error は hooks_config 行で報告済み
    if not defs_dir.is_dir():
        add("warn", "hook registration",
            f"実登録が見つからないため未検証: {defs_dir}")
        return rows
    known = set()
    for h in hooks:
        hid = h["id"]
        known.add(hid)
        central = h.get("execution", "local") == "central"
        path = defs_dir / f"{hid}.json"
        if not path.is_file():
            if central:
                add("ok", f"hook registration {hid}",
                    "central: 実登録なし（正しい）")
            else:
                add("warn", f"hook registration {hid}",
                    "実登録なし（未登録）")
            continue
        try:
            reg = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            add("warn", f"hook registration {hid}",
                f"定義JSONが読めない: {exc}")
            continue
        diffs: list[str] = []
        enabled = reg.get("enabled")
        if central and enabled:
            diffs.append("central なのに enabled（停止が必要）")
        if not central and not enabled:
            diffs.append("enabled=false（停止中）")
        poll = reg.get("poll_interval_secs")
        if poll != h["poll_sec"]:
            diffs.append(f"poll 実登録{poll}秒/正本{h['poll_sec']}秒")
        prompt = reg.get("prompt")
        if not _prompt_matches(h["wake_prompt"], prompt, agent):
            plen = len(prompt) if isinstance(prompt, str) else -1
            digest = (hashlib.sha256(prompt.encode()).hexdigest()[:12]
                      if isinstance(prompt, str) else "-")
            diffs.append(
                f"wake_prompt 不一致（実登録{plen}字 sha256:{digest} / "
                f"正本{len(h['wake_prompt'])}字）")
        script_path = reg.get("script_path")
        if not isinstance(script_path, str) \
                or Path(script_path).name != h["script"]:
            diffs.append(f"script_path 不一致（正本 {h['script']}）")
        else:
            real = Path(script_path).expanduser()
            canon = repo / hooks_config.SCRIPTS_DIR_REL / h["script"]
            if not real.is_file():
                diffs.append("script 実体が無い")
            elif canon.is_file() and real.read_bytes() != canon.read_bytes():
                diffs.append("script 本文が正本と不一致")
        if diffs:
            add("warn", f"hook registration {hid}", "; ".join(diffs))
        else:
            add("ok", f"hook registration {hid}",
                "central: 停止済み・正本一致" if central else "正本一致")
    for path in sorted(defs_dir.glob("muse-brain-*.json")):
        if path.stem not in known:
            add("warn", f"hook registration {path.stem}",
                "正本に無い実登録（余剰）")
    return rows


def diagnose(repo: Path, agent: str | None = None,
             hooks_dir: Path | None = None,
             check_hook_registration: bool = True) -> dict:
    repo = Path(repo)
    rows: list[dict] = []

    def add(level: str, name: str, detail: str = "") -> None:
        rows.append({"level": level, "name": name, "detail": detail})

    if not repo.is_dir():
        add("error", "repo", f"存在しない: {repo}")
        return {"repo": str(repo), "rows": rows,
                "counts": _counts(rows), "ok": False}
    for rel in REQUIRED_FILES:
        p = repo / rel
        if p.exists():
            add("ok", f"file {rel}")
        else:
            add("error", f"file {rel}", "missing")
    add("ok" if _import_ok("yaml") else "error", "python yaml",
        "requirements.txt を install")
    add("ok" if _import_ok("cryptography") else "warn", "python cryptography",
        "App鍵/JWT 経路で必要（無ければ dry-run のみ）")

    if (repo / "config" / "hooks.yaml").is_file():
        errors = hooks_config.check_hooks(repo)
        if errors:
            for e in errors:
                add("error", "hooks_config", e)
        else:
            add("ok", "hooks_config")

    if check_hook_registration and (repo / "config" / "hooks.yaml").is_file():
        rows.extend(hook_registration_rows(repo, agent, hooks_dir))

    if (repo / "tools" / "validate.py").is_file():
        res = validate_repo(repo, repo_only=True, agent=agent or "example-agent")
        for e in res.errors:
            add("error", "validate", e)
        for w in res.warnings:
            add("warn", "validate", w)
        if not res.errors:
            add("ok", "validate")

    if (repo / "tools" / "scan_secrets.py").is_file():
        errors = scan_secrets.scan_repo(repo)
        for e in errors:
            add("error", "scan_secrets", e)
        if not errors:
            add("ok", "scan_secrets")

    hook_dir = repo / "tools-dist" / "hooks"
    hook_scripts = sorted(hook_dir.glob("*.sh")) if hook_dir.is_dir() else []
    if hook_scripts:
        syntax_errors = []
        bash_available = True
        try:
            for script in hook_scripts:
                proc = subprocess.run(
                    ["bash", "-n", str(script)], capture_output=True,
                    text=True, timeout=15)
                if proc.returncode != 0:
                    syntax_errors.append(
                        f"{script.name}: {(proc.stderr or '').strip()[:200]}")
        except FileNotFoundError:
            bash_available = False
        for e in syntax_errors:
            add("error", "hook syntax", e)
        if not bash_available:
            add("warn", "hook syntax", "bash が見つからないため未検証")
        elif not syntax_errors:
            add("ok", "hook syntax", f"{len(hook_scripts)} script(s)")
        try:
            sc = subprocess.run(
                ["shellcheck", "-S", "error",
                 *[str(s) for s in sorted(hook_dir.glob("*.sh"))]],
                capture_output=True, text=True, timeout=30)
            if sc.returncode != 0:
                add("error", "shellcheck",
                    (sc.stdout or sc.stderr).strip()[:300])
            else:
                add("ok", "shellcheck")
        except FileNotFoundError:
            pass

    wrangler_dir = repo / ".wrangler"
    if wrangler_dir.exists():
        is_git = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True).returncode == 0
        if is_git:
            tracked = subprocess.run(
                ["git", "-C", str(repo), "ls-files", ".wrangler"],
                capture_output=True, text=True).stdout.strip()
            if tracked:
                add("error", ".wrangler",
                    "wrangler cache が git 追跡されている")
            else:
                ignored = subprocess.run(
                    ["git", "-C", str(repo), "check-ignore", "-q", ".wrangler"],
                    capture_output=True).returncode == 0
                if ignored:
                    add("ok", ".wrangler", "untracked (ignored)")
                else:
                    add("error", ".wrangler",
                        ".gitignore に .wrangler/ を追加すること")
        else:
            gi = repo / ".gitignore"
            ignored = gi.is_file() and any(
                ln.strip() in (".wrangler", ".wrangler/")
                for ln in gi.read_text(encoding="utf-8").splitlines())
            add("ok" if ignored else "warn", ".wrangler",
                "non-git dir" if ignored else "non-git dir（.wrangler 未ignore）")

    desired_files = []
    for pattern in ("desired/*.json", "index/desired-*.json"):
        desired_files.extend(sorted(repo.glob(pattern)))
    if desired_files:
        bad = 0
        for path in desired_files:
            try:
                client.validate_desired(
                    json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError, client.ClientError) as exc:
                add("error", f"desired {path.relative_to(repo)}", str(exc))
                bad += 1
        if not bad:
            add("ok", "desired json", f"{len(desired_files)} file(s)")

    brain = repo / "config" / "brain.yaml"
    hosts = repo / "config" / "hosts.yaml"
    if brain.is_file() and hosts.is_file():
        add("ok", "instance config", "config/brain.yaml, config/hosts.yaml")
    else:
        add("warn", "instance config",
            "public clone は未配置（bootstrap で sample を重ねる）")
    agents = repo / "agents"
    if agents.is_dir():
        missing = check_skeleton.check_repo(repo)
        bad = {k: v for k, v in missing.items() if v}
        if bad:
            for name, items in bad.items():
                add("warn", f"skeleton {name}", ", ".join(items))
        else:
            add("ok", "agent skeleton")
    return {"repo": str(repo), "rows": rows,
            "counts": _counts(rows), "ok": not any(
                r["level"] == "error" for r in rows)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="repo/instance doctor")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--agent", default=None)
    ap.add_argument("--hooks-dir", default=None,
                    help="実登録の置き場（既定 ~/hooks）")
    ap.add_argument("--no-hook-registration", action="store_true",
                    help="実登録との乖離チェックを行わない")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    result = diagnose(Path(args.repo), args.agent,
                      Path(args.hooks_dir) if args.hooks_dir else None,
                      not args.no_hook_registration)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for r in result["rows"]:
            detail = f": {r['detail']}" if r["detail"] else ""
            print(f"[{r['level']}] {r['name']}{detail}")
        c = result["counts"]
        print(f"doctor: {c['ok']} ok, {c['warn']} warn, {c['error']} error")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
