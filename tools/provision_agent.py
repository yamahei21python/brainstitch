#!/usr/bin/env python3
"""新規 VM の one-shot bootstrap（provision）。

1回の `--apply` 実行で、agent の実行環境を正本から揃える（冪等）:
  - venv 作成＋requirements.txt install
  - agent.env（非秘密キーのみ。既存値は上書きしない）
  - 配布 hook スクリプト配置（script_sync と同一スコープ・backup＋atomic）
  - hook 登録 JSON 生成（実登録は Muse runtime 側で agent が行う）
  - コアファイル同期（content-sync＋symlink。runtime 保護で書けない
    ものは skip として残タスクに出す）
  - decisions 投影 timer（AI-activity-calendar の installer を呼ぶ）
  - 任意コンポーネント（--with local-search,delegate-launch）
  - 最後に verify_adoption を実行（core・timer も確認）

秘密（App 鍵・token）は作成も出力もせず、存在チェックのみ。
VM 固有値（パス・ユーザー・proxy）は引数 / agent.env / 各 installer に閉じる。
既定は plan（書込しない）。`--apply` で実行する。

使い方:
  python3 tools/provision_agent.py --repo ~/muse-brain --agent MacMuse
  python3 tools/provision_agent.py --repo ~/muse-brain --agent MacMuse --apply \
      --calendar-repo ~/AI-activity-calendar
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, load_yaml  # noqa: E402
from envfile import expand_path, parse_env_file  # noqa: E402
import hooks_config  # noqa: E402
import link_sync  # noqa: E402
from link_render import fixed_path_map  # noqa: E402
import script_sync  # noqa: E402
import verify_adoption  # noqa: E402

OPTIONAL_COMPONENTS = ("local-search", "delegate-launch")
DEFAULT_VENV_NAME = "muse-brain-venv"
DEFAULT_CALENDAR_CONFIG = "ai-activity-calendar/config.json"


def _step(name: str, action: str, detail: str = "", **extra) -> dict:
    return {"step": name, "action": action, "detail": detail, **extra}


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _tail(text: str, limit: int = 300) -> str:
    return (text or "").strip()[-limit:]


def _run(cmd, runner=None, timeout: int = 600, env=None, cwd=None):
    runner = runner or subprocess.run
    try:
        return runner(cmd, capture_output=True, text=True,
                      timeout=timeout, env=env, cwd=cwd)
    except (OSError, subprocess.SubprocessError) as exc:
        return SimpleNamespace(returncode=127, stdout="",
                               stderr=f"{type(exc).__name__}: {exc}")


def agent_row(repo: Path, agent: str) -> dict | None:
    path = repo / "config" / "hosts.yaml"
    try:
        hosts = (load_yaml(path) or {}).get("hosts") or []
    except Exception:
        return None
    return next((h for h in hosts
                 if isinstance(h, dict) and h.get("agent") == agent), None)


def venv_python(venv_dir: Path) -> Path:
    return venv_dir / "bin" / "python"


def _venv_ready(py: Path, runner=None) -> bool:
    if not (py.is_file() and os.access(py, os.X_OK)):
        return False
    r = _run([str(py), "-c", "import yaml, cryptography"], runner, timeout=30)
    return r.returncode == 0


def venv_step(venv_dir: Path, repo: Path, apply: bool, runner=None) -> dict:
    py = venv_python(venv_dir)
    if _venv_ready(py, runner):
        return _step("venv", "ok", f"venv 済み: {py}", python=str(py))
    if not apply:
        detail = ("venv 作成＋requirements install" if not py.exists()
                  else "requirements install（yaml/cryptography 不足）")
        return _step("venv", "would-change", detail, python=str(py))
    if not py.is_file():
        r = _run([sys.executable, "-m", "venv", str(venv_dir)],
                 runner, timeout=180)
        if r.returncode != 0:
            return _step("venv", "error",
                         "venv 作成失敗: " + _tail(r.stderr), python=str(py))
    pip = venv_dir / "bin" / "pip"
    req = repo / "requirements.txt"
    cmd = ([str(pip), "install", "-q", "-r", str(req)] if req.is_file()
           else [str(pip), "install", "-q", "pyyaml", "cryptography"])
    r = _run(cmd, runner, timeout=900)
    if r.returncode != 0 or not _venv_ready(py, runner):
        return _step("venv", "error",
                     "pip install 失敗: " + _tail(r.stderr), python=str(py))
    return _step("venv", "changed", f"venv 作成＋依存導入: {py}",
                 python=str(py))


def desired_env_values(repo: Path, agent: str, row: dict,
                       venv_py: Path) -> dict[str, str]:
    return {
        "MUSE_BRAIN_AGENT": agent,
        "MUSE_BRAIN_REPO": str(repo),
        "MUSE_BRAIN_PY": str(venv_py),
        "MUSE_BRAIN_APP_ID": str(row.get("app_id")),
        "MUSE_BRAIN_INSTALLATION_ID": str(row.get("installation_id")),
    }


def _render_env_from_template(repo: Path, values: dict[str, str]) -> str:
    tpl_path = repo / "tools" / "agent.env.example"
    tpl = (tpl_path.read_text(encoding="utf-8") if tpl_path.is_file()
           else "".join(f"{k}={v}\n" for k, v in values.items()))
    lines, seen = [], set()
    for line in tpl.splitlines():
        m = re.match(r"^([A-Z0-9_]+)=", line)
        if m and m.group(1) in values:
            lines.append(f"{m.group(1)}={values[m.group(1)]}")
            seen.add(m.group(1))
        else:
            lines.append(line)
    for k, v in values.items():
        if k not in seen:
            lines.append(f"{k}={v}")
    return "\n".join(lines) + "\n"


def env_step(env_file: Path, repo: Path, values: dict[str, str],
             apply: bool) -> dict:
    env_file = Path(env_file)
    existing = parse_env_file(env_file) if env_file.is_file() else {}
    missing = [k for k in values if not existing.get(k)]
    mode_bad = (env_file.is_file()
                and bool(stat.S_IMODE(env_file.stat().st_mode) & 0o077))
    if env_file.is_file() and not missing and not mode_bad:
        return _step("agent.env", "ok", f"{env_file}（必須キーあり・600）")
    if not apply:
        what = []
        if not env_file.is_file():
            what.append("新規作成")
        if missing:
            what.append("追記: " + ", ".join(missing))
        if mode_bad:
            what.append("権限を600へ")
        return _step("agent.env", "would-change",
                     f"{env_file}: " + " / ".join(what))
    env_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(env_file.parent, 0o700)
    except OSError:
        pass
    if not env_file.is_file():
        text = _render_env_from_template(repo, values)
        atomic_write(env_file, text.encode("utf-8"), 0o600)
        return _step("agent.env", "changed",
                     f"{env_file} を新規作成（秘密は含まない）")
    text = env_file.read_text(encoding="utf-8")
    if missing:
        add = [f"{k}={values[k]}" for k in missing]
        if text and not text.endswith("\n"):
            text += "\n"
        atomic_write(env_file, (text + "\n".join(add) + "\n").encode("utf-8"),
                     0o600)
    if mode_bad or missing:
        os.chmod(env_file, 0o600)
    return _step("agent.env", "changed",
                 f"{env_file}: 追記 {', '.join(missing) or 'なし'} / 権限600")


def hooks_step(repo: Path, hooks_dir: Path, sync_state: Path,
               apply: bool) -> dict:
    src = repo / "tools-dist" / "hooks"
    scripts = script_sync.dist_scripts(src)
    if not scripts:
        return _step("hooks", "error", f"配布スクリプトが無い: {src}")
    broken = [p.name for p in scripts if p.stat().st_size == 0]
    if broken:
        return _step("hooks", "error", "正本が空ファイル: " + ", ".join(broken))
    diffs = []
    for p in scripts:
        dest = hooks_dir / p.name
        if not dest.is_file():
            diffs.append(f"{p.name}:未配置")
        elif _sha(dest) != _sha(p):
            diffs.append(f"{p.name}:差分")
    if not apply:
        if diffs:
            return _step("hooks", "would-change",
                         f"{hooks_dir}: " + ", ".join(diffs))
        return _step("hooks", "ok", f"{hooks_dir}（{len(scripts)}本一致）")
    res = script_sync.sync_scripts(src, hooks_dir, sync_state)
    if res["errors"]:
        return _step("hooks", "error", "; ".join(res["errors"]))
    if res["synced"]:
        return _step("hooks", "changed",
                     f"{hooks_dir}: 配置 {', '.join(res['synced'])}",
                     backup=res.get("backup"))
    return _step("hooks", "ok", f"{hooks_dir}（{len(scripts)}本一致）")


def registration_step(repo: Path, agent: str, state_dir: Path,
                      apply: bool) -> dict:
    hooks, errors = hooks_config.load_hooks(repo)
    if errors:
        return _step("registration", "error", "; ".join(errors))
    rendered = hooks_config.render_registration(hooks, agent)
    dest = state_dir / f"registration.{agent}.json"
    current = dest.read_text(encoding="utf-8") if dest.is_file() else None
    if current == rendered:
        return _step("registration", "ok", str(dest), path=str(dest))
    if not apply:
        return _step("registration", "would-change",
                     f"{dest} を生成", path=str(dest))
    atomic_write(dest, rendered.encode("utf-8"), 0o600)
    return _step("registration", "changed", f"{dest} を生成", path=str(dest))


def core_step(repo: Path, home: Path, agent: str, state_dir: Path,
              apply: bool) -> dict:
    modes = link_sync.load_sync_modes(repo, agent)
    try:
        results = link_sync.content_sync(
            repo, home, agent, state_dir=state_dir,
            backup_root=home / "backups", dry_run=not apply)
    except Exception as exc:  # noqa: BLE001
        return _step("core", "error",
                     f"content-sync 失敗: {type(exc).__name__}: {exc}")
    items = [(r.get("key") or r.get("fixed"), r.get("action"))
             for r in results]
    for entry in fixed_path_map(repo, home, agent):
        key = link_sync._sync_key(home, entry["fixed"])
        mode = modes.get(key or "", {"method": "symlink", "enabled": False})
        if mode["method"] == "content-sync":
            continue
        fixed, target = entry["fixed"], entry["target"]
        label = key or str(fixed)
        if fixed.is_symlink() and os.readlink(fixed) == str(target):
            items.append((label, "ok"))
        elif fixed.exists() and not fixed.is_symlink():
            items.append((label, "skip-real-file"))
        elif apply:
            link_sync._relink(fixed, target)
            items.append((label, "linked"))
        else:
            items.append((label, "would-link"))
    changed = {"synced", "evacuated+synced", "linked"}
    would = {"would-sync", "would-evacuate+sync", "would-link"}
    acts = [a for _, a in items]
    skipped = [f"{k}:{a}" for k, a in items if a.startswith("skip-")]
    if not apply:
        n_would = sum(a in would for a in acts)
        return _step("core", "would-change" if n_would else "ok",
                     f"{len(items)}件（would: {n_would}）", skipped=skipped)
    n_changed = sum(a in changed for a in acts)
    return _step("core", "changed" if n_changed else "ok",
                 f"{len(items)}件（changed: {n_changed}）", skipped=skipped)


def timer_step(repo: Path, agent: str, home: Path, calendar_repo: Path | None,
               calendar_config: Path | None, apply: bool,
               runner=None) -> dict:
    if calendar_repo is None:
        return _step(
            "decisions_timer", "skipped",
            "AI-activity-calendar 未指定（--calendar-repo を付けて再実行）",
            remaining="decisions投影timer: AI-activity-calendar を取得し "
                      "--calendar-repo で再実行")
    inst = Path(calendar_repo) / "deploy" / "install-project-timer.sh"
    if not inst.is_file():
        return _step("decisions_timer", "error", f"installer が無い: {inst}")
    config = (Path(calendar_config) if calendar_config
              else home / ".config" / DEFAULT_CALENDAR_CONFIG)
    if not config.is_file():
        return _step(
            "decisions_timer", "awaiting-human",
            f"calendar config が無い: {config}（本人が配置する個人設定）",
            remaining=f"AI-activity-calendar config を本人が配置: {config}")
    decisions = repo / "decisions"
    if not decisions.is_dir():
        return _step("decisions_timer", "error",
                     f"decisions dir が無い: {decisions}")
    def _unit_snapshot() -> dict[str, str | None]:
        # installer が書く unit（user/system 両候補）の内容ハッシュ。
        # 再実行で内容不変なら changed と表示しない（冪等表示）。
        snap: dict[str, str | None] = {}
        for _scope, path in verify_adoption._timer_units(home):
            for name in ("ai-activity-project.timer",
                         "ai-activity-project.service"):
                p = path.parent / name
                snap[str(p)] = _sha(p)
        return snap

    before = _unit_snapshot()
    if not apply:
        if before:
            return _step("decisions_timer", "ok",
                         "ai-activity-project.timer 設置済み"
                         "（installer 再実行で内容確認）")
        return _step("decisions_timer", "would-change",
                     f"install-project-timer.sh を実行（{agent}）")
    env = {**os.environ, "HOME": str(home)}
    r = _run(["bash", str(inst), agent, str(decisions), str(config)],
             runner, timeout=180, env=env)
    if r.returncode != 0:
        return _step("decisions_timer", "error",
                     "installer 失敗: " + _tail(r.stderr or r.stdout))
    after = _unit_snapshot()
    if before and before == after:
        return _step("decisions_timer", "ok",
                     "ai-activity-project.timer 設置済み（変更なし）")
    return _step("decisions_timer", "changed",
                 "ai-activity-project.timer を設置")


def optional_steps(repo: Path, home: Path, with_list: list[str], apply: bool,
                   runner=None) -> list[dict]:
    steps = []
    for name in with_list:
        if name == "local-search":
            inst = repo / "tools-dist" / "local-search" / "install.sh"
            if not inst.is_file():
                steps.append(_step("with:local-search", "error",
                                   f"installer が無い: {inst}"))
                continue
            if not apply:
                steps.append(_step(
                    "with:local-search", "would-change",
                    "install.sh を実行（要ネットワーク・root）"))
                continue
            env = {**os.environ, "HOME": str(home)}
            r = _run(["bash", str(inst)], runner, timeout=1800, env=env)
            if r.returncode != 0:
                steps.append(_step("with:local-search", "error",
                                   "install.sh 失敗: "
                                   + _tail(r.stderr or r.stdout)))
            else:
                steps.append(_step("with:local-search", "changed",
                                   "local-search を導入"))
        elif name == "delegate-launch":
            src = repo / "tools-dist" / "delegate-launch" / "delegate_launch.py"
            dest = home / "bin" / "delegate_launch.py"
            if not src.is_file():
                steps.append(_step("with:delegate-launch", "error",
                                   f"正本が無い: {src}"))
                continue
            if dest.is_file() and _sha(dest) == _sha(src):
                steps.append(_step("with:delegate-launch", "ok", str(dest)))
                continue
            if not apply:
                steps.append(_step("with:delegate-launch", "would-change",
                                   f"{dest} へ配置"))
                continue
            atomic_write(dest, src.read_bytes(), 0o755)
            steps.append(_step("with:delegate-launch", "changed",
                               f"{dest} へ配置"))
        else:
            steps.append(_step(f"with:{name}", "error",
                               "未知のコンポーネント（local-search / "
                               "delegate-launch）"))
    return steps


def parse_with(values) -> list[str]:
    out = []
    for v in values or []:
        out += [x.strip() for x in v.split(",") if x.strip()]
    return sorted(dict.fromkeys(out))


def _resolve_venv(venv: Path | None, existing_env: dict[str, str],
                  home: Path) -> Path:
    if venv is not None:
        return Path(venv)
    if existing_env.get("MUSE_BRAIN_PY"):
        py = expand_path(existing_env["MUSE_BRAIN_PY"])
        if py.name == "python":
            return py.parent.parent
    return home / DEFAULT_VENV_NAME


def _expand_with_home(value: str, home: Path) -> Path:
    value = str(value)
    if value == "~" or value.startswith("~/"):
        return home / value[2:] if value.startswith("~/") else home
    return expand_path(value)


def _remaining(steps: list[dict], row: dict, state_dir: Path,
               agent: str, home: Path) -> list[str]:
    remaining = []
    key_path = row.get("key_path")
    if key_path:
        kp = _expand_with_home(key_path, home)
        if not kp.is_file():
            remaining.append(
                f"App 鍵を本人が配置: {kp}（秘密。provision は作成しない）")
    for st in steps:
        if st.get("remaining"):
            remaining.append(st["remaining"])
    remaining.append(
        f"Muse hook登録（agent作業）: {state_dir}/registration.{agent}.json "
        "の register=true を hooks 機能で登録/更新")
    for st in steps:
        if st["step"] != "core":
            continue
        for item in st.get("skipped", []):
            path, _, action = item.partition(":")
            if action == "skip-protected":
                remaining.append(
                    f"core 書込保護のため agent の write ツールで同期: {path}")
            elif action in ("skip-shrink-guard", "skip-real-file",
                            "skip-no-source"):
                remaining.append(f"core 保留（{action}）: {path}")
    return remaining


def provision(repo: Path, agent: str, *, home: Path | None = None,
              env_file: Path | None = None, hooks_dir: Path | None = None,
              state_dir: Path | None = None, venv: Path | None = None,
              apply: bool = False, with_components=(),
              calendar_repo: Path | None = None,
              calendar_config: Path | None = None,
              skip_core: bool = False, skip_timer: bool = False,
              registry_path: Path | None = None,
              runner=None) -> dict:
    repo = Path(repo)
    home = Path(home) if home else Path.home()
    env_file = (Path(env_file) if env_file
                else home / ".config" / "muse-brain" / "agent.env")
    hooks_dir = Path(hooks_dir) if hooks_dir else home / "hooks" / "scripts"
    state_dir = (Path(state_dir) if state_dir
                 else home / "hooks" / "state")
    if not (repo / "config" / "hooks.yaml").is_file():
        return {"agent": agent, "repo": str(repo), "apply": apply,
                "ok": False, "remaining": [], "verify": None,
                "steps": [_step("preflight", "error",
                                f"repo に config/hooks.yaml が無い: {repo}")]}
    row = agent_row(repo, agent)
    if row is None:
        return {"agent": agent, "repo": str(repo), "apply": apply,
                "ok": False, "remaining": [], "verify": None,
                "steps": [_step("preflight", "error",
                                f"config/hosts.yaml に {agent} の行が無い")]}
    steps = [_step("preflight", "ok", f"{repo} / agent={agent}")]
    existing_env = parse_env_file(env_file) if env_file.is_file() else {}
    venv_dir = _resolve_venv(venv, existing_env, home)
    vstep = venv_step(venv_dir, repo, apply, runner)
    steps.append(vstep)
    venv_py = Path(vstep.get("python") or venv_python(venv_dir))
    values = desired_env_values(repo, agent, row, venv_py)
    steps.append(env_step(env_file, repo, values, apply))
    steps.append(hooks_step(repo, hooks_dir, state_dir / "script-sync",
                            apply))
    steps.append(registration_step(repo, agent, state_dir, apply))
    if skip_core:
        steps.append(_step("core", "skipped", "指定によりスキップ"))
    else:
        steps.append(core_step(repo, home, agent, state_dir, apply))
    if skip_timer:
        steps.append(_step("decisions_timer", "skipped", "指定によりスキップ"))
    else:
        steps.append(timer_step(repo, agent, home, calendar_repo,
                                calendar_config, apply, runner))
    steps += optional_steps(repo, home, parse_with(with_components),
                            apply, runner)
    report = verify_adoption.verify(
        repo, agent, env_file, hooks_dir, registry_path, home=home,
        check_core=not skip_core, check_timer=not skip_timer)
    verify_info = {"complete": not report.todo, "todo": report.todo,
                   "manual": report.manual, "done_count": len(report.done)}
    errors = any(st["action"] == "error" for st in steps)
    ok = (not errors) and (not apply or not report.todo)
    return {
        "agent": agent, "repo": str(repo), "apply": apply,
        "home": str(home), "ok": ok, "steps": steps,
        "remaining": _remaining(steps, row, state_dir, agent, home),
        "verify": verify_info,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="新規 VM の one-shot bootstrap（plan 既定・--apply で実行）")
    ap.add_argument("--repo", default=os.environ.get("MUSE_BRAIN_REPO", "."))
    ap.add_argument("--agent", default=os.environ.get("MUSE_BRAIN_AGENT"))
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--env-file", default=None)
    ap.add_argument("--hooks-dir", default=None)
    ap.add_argument("--state-dir", default=None)
    ap.add_argument("--venv", default=None,
                    help="venv パス（既定: 既存 agent.env の MUSE_BRAIN_PY "
                         "または ~/muse-brain-venv）")
    ap.add_argument("--apply", action="store_true",
                    help="実際に作成・配置する（既定は plan のみ）")
    ap.add_argument("--with", dest="with_components", action="append",
                    default=[], help="任意コンポーネント（local-search,"
                                     "delegate-launch。カンマ区切り可）")
    ap.add_argument("--calendar-repo", default=None,
                    help="AI-activity-calendar の clone（decisions投影timer）")
    ap.add_argument("--calendar-config", default=None,
                    help="AI-activity-calendar config.json（既定: "
                         "~/.config/ai-activity-calendar/config.json）")
    ap.add_argument("--hooks-registry", default=None,
                    help="hook 登録一覧 JSON（任意。verify の機械照合に使用）")
    ap.add_argument("--skip-core", action="store_true")
    ap.add_argument("--skip-timer", action="store_true")
    args = ap.parse_args(argv)
    if not args.agent:
        ap.error("--agent is required (or set MUSE_BRAIN_AGENT)")
    result = provision(
        expand_path(args.repo), args.agent,
        home=expand_path(args.home),
        env_file=expand_path(args.env_file) if args.env_file else None,
        hooks_dir=expand_path(args.hooks_dir) if args.hooks_dir else None,
        state_dir=expand_path(args.state_dir) if args.state_dir else None,
        venv=expand_path(args.venv) if args.venv else None,
        apply=args.apply, with_components=args.with_components,
        calendar_repo=(expand_path(args.calendar_repo)
                       if args.calendar_repo else None),
        calendar_config=(expand_path(args.calendar_config)
                         if args.calendar_config else None),
        skip_core=args.skip_core, skip_timer=args.skip_timer,
        registry_path=(expand_path(args.hooks_registry)
                       if args.hooks_registry else None))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
