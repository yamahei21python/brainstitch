#!/usr/bin/env python3
"""導入検証（#49/#50/#51）: 自 agent 環境が正本と一致しているか一括チェック。

使い方:
  <venv>/bin/python tools/verify_adoption.py --repo <clone> --agent <agent名>
      [--env-file ~/.config/muse-brain/agent.env]
      [--hooks-dir ~/hooks/scripts]
      [--hooks-registry <登録一覧JSON>] [--json]

結果は 完了 / 未完了 / 理由 形式で出す。秘密の値は一切出さない
（agent.env はキー有無と、hosts.yaml との App ID 一致可否だけを見る）。
exit: 0=未完了なし（要手動確認が残る場合も含む）/ 1=未完了あり。
登録状態は実行基盤側の情報のため、--hooks-registry が無い場合は
「要手動確認」として残す（hooks.list で目視確認し報告に含める）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import load_yaml  # noqa: E402
from envfile import expand_path, parse_env_file  # noqa: E402
from hooks_config import (REGISTRATION_REL, build_registration,  # noqa: E402
                          check_hooks, load_hooks)
from script_sync import dist_scripts  # noqa: E402

REQUIRED_ENV_KEYS = ("MUSE_BRAIN_AGENT", "MUSE_BRAIN_REPO", "MUSE_BRAIN_PY",
                     "MUSE_BRAIN_APP_ID", "MUSE_BRAIN_INSTALLATION_ID")
OPTIONAL_ENV_KEYS = ("MUSE_BRAIN_REPO_SLUG", "MUSE_BRAIN_WATCH_ISSUES",
                     "MUSE_BRAIN_STATE_DIR", "MUSE_BRAIN_HOOKS_DIR",
                     "MUSE_BRAIN_SCRIPTS_DIR", "MUSE_BRAIN_HOOKS_REGISTRY")


def _sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


class Report:
    def __init__(self) -> None:
        self.done: list[str] = []
        self.todo: list[str] = []      # 未完了（理由つき）
        self.manual: list[str] = []    # 要手動確認

    def ok(self, msg: str) -> None:
        self.done.append(msg)

    def ng(self, msg: str) -> None:
        self.todo.append(msg)

    def manual_check(self, msg: str) -> None:
        self.manual.append(msg)

    def render(self, agent: str) -> str:
        lines = [f"導入検証（{agent}）", "完了:"]
        lines += [f"- {m}" for m in self.done] or ["- なし"]
        lines.append("未完了:")
        lines += [f"- {m}" for m in self.todo] or ["- なし"]
        lines.append("要手動確認:")
        lines += [f"- {m}" for m in self.manual] or ["- なし"]
        lines.append("理由: " + ("上記未完了を解消して再実行すること"
                                  if self.todo else
                                  "未完了なし。要手動確認は hooks.list 等で"
                                  "確認し報告に含めること"))
        return "\n".join(lines)

    def as_dict(self, agent: str) -> dict:
        return {"agent": agent, "done": self.done, "todo": self.todo,
                "manual": self.manual, "complete": not self.todo}


def _check_env(report: Report, env_file: Path, agent: str,
               repo: Path) -> dict[str, str]:
    if not env_file.is_file():
        report.ng(f"agent.env が無い: {env_file}"
                  "（docs/adoption-guide.md の手順で作成）")
        return {}
    mode = stat.S_IMODE(env_file.stat().st_mode)
    if mode & 0o077:
        report.ng(f"agent.env の権限が緩い: mode {mode:o}（600 にすること）")
    else:
        report.ok(f"agent.env 存在・権限600: {env_file}")
    env = parse_env_file(env_file)
    # 環境変数があればそちら優先（配布スクリプトと同じ規則）。
    merged = {**env, **{k: v for k, v in os.environ.items()
                         if k.startswith("MUSE_BRAIN_") and v}}
    missing = [k for k in REQUIRED_ENV_KEYS if not merged.get(k)]
    if missing:
        report.ng("agent.env 必須キー不足: " + ", ".join(missing))
    else:
        report.ok("agent.env 必須キー揃い（"
                  + ", ".join(REQUIRED_ENV_KEYS) + "）")
    if merged.get("MUSE_BRAIN_AGENT") not in (None, "", agent):
        report.ng(f"MUSE_BRAIN_AGENT が --agent {agent} と不一致")
    env_repo = merged.get("MUSE_BRAIN_REPO")
    if env_repo and expand_path(env_repo).resolve() != repo.resolve():
        report.ng("MUSE_BRAIN_REPO が --repo と不一致"
                  f"（env: {env_repo} / --repo: {repo}）")
    py = merged.get("MUSE_BRAIN_PY")
    if py:
        py_path = expand_path(py)
        if not (py_path.is_file() and os.access(py_path, os.X_OK)):
            report.ng(f"MUSE_BRAIN_PY が実行可能でない: {py}")
        else:
            r = subprocess.run(
                [str(py_path), "-c", "import yaml, cryptography"],
                capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                report.ng("MUSE_BRAIN_PY で yaml/cryptography が"
                          " import できない（venv を確認）")
            else:
                report.ok(f"MUSE_BRAIN_PY 実行可・yaml/cryptography あり: {py}")
    # hosts.yaml 正本と App ID が一致するか（値は出さない）。
    hosts_path = repo / "config" / "hosts.yaml"
    if hosts_path.is_file():
        try:
            hosts = (load_yaml(hosts_path) or {}).get("hosts") or []
            row = next((h for h in hosts
                        if isinstance(h, dict) and h.get("agent") == agent),
                       None)
        except Exception:
            row = None
        if row is None:
            report.manual_check(f"config/hosts.yaml に {agent} の行が無い"
                          "（App ID 照合不可）")
        elif merged.get("MUSE_BRAIN_APP_ID") and \
                merged.get("MUSE_BRAIN_INSTALLATION_ID"):
            if str(row.get("app_id")) == merged["MUSE_BRAIN_APP_ID"] and \
                    str(row.get("installation_id")) == \
                    merged["MUSE_BRAIN_INSTALLATION_ID"]:
                report.ok("App ID / Installation ID が hosts.yaml 正本と一致")
            else:
                report.ng("App ID / Installation ID が hosts.yaml 正本と"
                          "不一致（自 agent の行の値を agent.env へ）")
    return merged


def _check_repo_and_hooks(report: Report, repo: Path) -> list[dict]:
    if not (repo / "config" / "hooks.yaml").is_file():
        report.ng(f"repo に config/hooks.yaml が無い: {repo}（clone を確認）")
        return []
    r = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short",
                        "HEAD"], capture_output=True, text=True)
    if r.returncode == 0:
        report.ok(f"repo HEAD: {r.stdout.strip()}（{repo}）")
    else:
        report.manual_check(f"repo の git HEAD が読めない: {repo}")
    errors = check_hooks(repo)
    if errors:
        for e in errors:
            report.ng(f"hooks 正本乖離: {e}")
    else:
        report.ok("config/hooks.yaml と生成物（heartbeat poll表・"
                  "README登録表・registration.template.json）が一致")
    hooks, load_errors = load_hooks(repo)
    if load_errors:
        return []
    return hooks


def _check_installed_scripts(report: Report, repo: Path,
                             hooks_dir: Path) -> None:
    src_dir = repo / "tools-dist" / "hooks"
    # 配布スクリプトの範囲は script_sync.dist_scripts が唯一正本
    # （script_sync / provision_agent / ここで同じ関数を使う）。
    scripts = dist_scripts(src_dir)
    if not scripts:
        report.ng(f"配布スクリプトが無い: {src_dir}")
        return
    if hooks_dir.resolve() == src_dir.resolve():
        report.manual_check("hooks 配置先が repo 内 tools-dist/hooks そのもの"
                      "（登録本文が repo 更新に追随するか手動確認）")
    bad = []
    for src in scripts:
        dest = hooks_dir / src.name
        if not dest.is_file():
            bad.append(f"{src.name}: 未配置")
        elif _sha256(dest) != _sha256(src):
            bad.append(f"{src.name}: hash不一致（旧版か手修正あり）")
    if bad:
        report.ng(f"配置スクリプトが正本と不一致（{hooks_dir}）: "
                  + "; ".join(bad)
                  + " → provision_agent.py --apply または adoption-guide の"
                  "手順でバイト同一に配置")
    else:
        report.ok(f"配置スクリプト{len(scripts)}本が正本とバイト同一"
                  f"（{hooks_dir}）")


def _check_core_files(report: Report, repo: Path, home: Path,
                      agent: str) -> None:
    """コアファイル（固定パス）の同期状態を link_sync.verify で確認する。"""
    import link_sync
    rows = link_sync.verify(repo, home, agent)
    bad = []
    checked = 0
    for row in rows:
        if row.get("enabled") is False:
            continue
        checked += 1
        if not row.get("ok"):
            fixed = Path(str(row.get("fixed", "")))
            try:
                label = fixed.relative_to(home).as_posix()
            except ValueError:
                label = str(row.get("key") or fixed)
            bad.append(label)
    if bad:
        report.ng("コアファイル未同期: " + ", ".join(bad)
                  + " → provision_agent.py --apply / link.py heal で同期")
    elif checked:
        report.ok(f"コアファイル同期 OK（{checked}件・{home}）")
    else:
        report.manual_check("コアファイルの同期状態を判定できない"
                            "（config/modes.yaml を確認）")


SYSTEM_UNIT_DIR = Path("/etc/systemd/system")
TIMER_UNIT_NAME = "ai-activity-project.timer"


def _timer_units(home: Path,
                 system_dir: Path | None = None) -> list[tuple[str, Path]]:
    """decisions 投影 timer の unit 候補（user・system 両方）。

    root 実行で user bus が無い VM では installer が system unit へ
    入れる一方、旧 user unit が残ることがある。片方だけ見ると
    「有効でない」と誤判定するため、存在する候補を全部返す。
    """
    units = []
    user = home / ".config" / "systemd" / "user" / TIMER_UNIT_NAME
    if user.is_file():
        units.append(("--user", user))
    system = (system_dir if system_dir is not None
              else SYSTEM_UNIT_DIR) / TIMER_UNIT_NAME
    if system.is_file():
        units.append(("", system))
    return units


def _timer_unit(home: Path) -> tuple[str, Path] | None:
    units = _timer_units(home)
    return units[0] if units else None


def _check_decisions_timer(report: Report, home: Path) -> None:
    units = _timer_units(home)
    if not units:
        report.ng("decisions投影timer未設置: ai-activity-project.timer が無い"
                  "（AI-activity-calendar deploy/install-project-timer.sh）")
        return
    if not shutil.which("systemctl"):
        report.manual_check(
            f"decisions投影timer unit あり（{units[0][1]}）。systemctl が"
            "無いため有効状態は手動確認")
        return
    inconclusive: list[str] = []
    disabled: list[str] = []
    for scope, path in units:
        cmd = ["systemctl", *([scope] if scope else []), "is-enabled",
               TIMER_UNIT_NAME]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            inconclusive.append(f"{path}: {type(exc).__name__}")
            continue
        if r.returncode == 0:
            report.ok(f"decisions投影timer 登録済み（{path}）")
            return
        out = (r.stderr or r.stdout).strip()
        # user bus 無し等の接続不能は「無効」ではなく判定不能。
        if "Failed to connect to bus" in out or "No medium found" in out:
            inconclusive.append(f"{path}: {out[:120]}")
        else:
            disabled.append(f"{path}: {out[:120]}")
    if inconclusive:
        report.manual_check("decisions投影timer の systemctl 確認不能: "
                            + " / ".join(inconclusive))
    else:
        report.ng("decisions投影timer が有効でない: "
                  + " / ".join(disabled))


def _check_registration(report: Report, repo: Path, hooks: list[dict],
                        agent: str, registry_path: Path | None) -> None:
    reg_file = repo / REGISTRATION_REL
    if reg_file.is_file():
        try:
            actual = json.loads(reg_file.read_text(encoding="utf-8"))
            expected = build_registration(hooks)
            if actual == expected:
                report.ok("registration.template.json が hooks.yaml 正本と一致")
            else:
                report.ng("registration.template.json が正本と不一致"
                          "（hooks_config.py --write で再生成）")
        except ValueError:
            report.ng("registration.template.json が JSON として読めない")
    local = [h for h in hooks if h.get("execution", "local") != "central"]
    central = [h for h in hooks if h.get("execution") == "central"]
    if registry_path is None or not registry_path.is_file():
        report.manual_check(
            "hook 登録状態は未検証（--hooks-registry 未指定）。"
            f"hooks.list で local {len(local)}本"
            f"（{', '.join(h['id'] for h in local)}）が enabled・"
            "poll が正本どおりか、central "
            f"{', '.join(h['id'] for h in central) or 'なし'} が"
            "停止/未登録かを確認すること")
        return
    try:
        raw = json.loads(registry_path.read_text(encoding="utf-8"))
    except ValueError:
        report.ng(f"hooks registry が JSON として読めない: {registry_path}")
        return
    entries = raw.get("hooks") if isinstance(raw, dict) else raw
    by_id = {e.get("id"): e for e in entries or []
             if isinstance(e, dict) and e.get("id")}
    bad = []
    for h in local:
        e = by_id.get(h["id"])
        if e is None:
            bad.append(f"{h['id']}: 未登録")
            continue
        if e.get("enabled") is False:
            bad.append(f"{h['id']}: disabled")
        poll = e.get("poll_interval_secs", e.get("poll_sec"))
        if poll is not None and int(poll) != h["poll_sec"]:
            bad.append(f"{h['id']}: poll {poll} != 正本 {h['poll_sec']}")
    for h in central:
        e = by_id.get(h["id"])
        if e is not None and e.get("enabled") is not False:
            bad.append(f"{h['id']}: central なのにローカル登録が有効"
                       "（停止すること）")
    if bad:
        report.ng("hook 登録が正本と不一致: " + "; ".join(bad))
    else:
        report.ok(f"hook 登録が正本と一致（local {len(local)}本 enabled・"
                  "central 停止）")


def verify(repo: Path, agent: str, env_file: Path, hooks_dir: Path,
           registry_path: Path | None = None, *,
           home: Path | None = None,
           check_core: bool = False,
           check_timer: bool = False) -> Report:
    report = Report()
    merged = _check_env(report, env_file, agent, repo)
    hooks = _check_repo_and_hooks(report, repo)
    if hooks:
        _check_installed_scripts(report, repo, hooks_dir)
        if registry_path is None and merged.get("MUSE_BRAIN_HOOKS_REGISTRY"):
            registry_path = expand_path(merged["MUSE_BRAIN_HOOKS_REGISTRY"])
        _check_registration(report, repo, hooks, agent, registry_path)
    if check_core or check_timer:
        home = home or Path.home()
    if check_core:
        _check_core_files(report, repo, home, agent)
    if check_timer:
        _check_decisions_timer(report, home)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="muse-brain 導入検証")
    ap.add_argument("--repo", default=os.environ.get("MUSE_BRAIN_REPO", "."))
    ap.add_argument("--agent", default=os.environ.get("MUSE_BRAIN_AGENT"))
    ap.add_argument("--env-file",
                    default=os.environ.get(
                        "MUSE_BRAIN_ENV_FILE",
                        str(Path.home() / ".config" / "muse-brain"
                            / "agent.env")))
    ap.add_argument("--hooks-dir",
                    default=os.environ.get(
                        "MUSE_BRAIN_HOOKS_DIR",
                        str(Path.home() / "hooks" / "scripts")))
    ap.add_argument("--hooks-registry", default=None,
                    help="登録一覧JSON（任意。無ければ要手動確認）")
    ap.add_argument("--home", default=str(Path.home()),
                    help="コアファイル・timer 確認に使う home（--check-core/--check-timer）")
    ap.add_argument("--check-core", action="store_true",
                    help="コアファイル（固定パス）の同期状態も確認")
    ap.add_argument("--check-timer", action="store_true",
                    help="decisions投影timer（ai-activity-project.timer）も確認")
    ap.add_argument("--full", action="store_true",
                    help="--check-core --check-timer を両方有効にする")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not args.agent:
        ap.error("--agent is required (or set MUSE_BRAIN_AGENT)")
    report = verify(expand_path(args.repo), args.agent, expand_path(args.env_file),
                    expand_path(args.hooks_dir),
                    expand_path(args.hooks_registry)
                    if args.hooks_registry else None,
                    home=expand_path(args.home),
                    check_core=args.check_core or args.full,
                    check_timer=args.check_timer or args.full)
    if args.json:
        print(json.dumps(report.as_dict(args.agent), ensure_ascii=False,
                         indent=2))
    else:
        print(report.render(args.agent))
    return 1 if report.todo else 0


if __name__ == "__main__":
    raise SystemExit(main())
