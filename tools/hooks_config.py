#!/usr/bin/env python3
"""hook 定義の単一正本 config/hooks.yaml から生成・検証する（決定論）。

生成先（GENERATED 区間だけを置き換える。区間外は触らない）:
  - tools/heartbeat.py の poll表 HOOKS
  - tools-dist/hooks/README.md の登録表
  - tools-dist/hooks/registration.template.json（登録JSON雛形、全体生成）

--check（既定）: 生成物が正本と一致するか、script ヘッダの poll 表記が
正本と一致するか、各 script に HATCH_HOOK_DRY_RUN ガード（dry run 時は
silent で即終了）があるかを検証し、乖離があれば列挙して exit 1。
ガード欠落は dry_run でも実処理が走る事故になる（2026-12-25 curator）。
--write: 生成区間・登録JSON雛形を正本から再生成する（冪等）。
--emit-registration [--agent <名>] [--out <path>]: 登録JSON雛形を出す
（既定 stdout）。--agent 指定時は wake_prompt 内の {agent} を置換する。
各 agent はこの JSON の register=true の hook だけを、script 本文・
poll_interval_secs・wake_prompt そのままで登録する（各自で組み立てない）。
validate.py が check_hooks() を呼ぶため、乖離は validate error になる。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import atomic_write, load_yaml  # noqa: E402

CONFIG_REL = "config/hooks.yaml"
HEARTBEAT_REL = "tools/heartbeat.py"
README_REL = "tools-dist/hooks/README.md"
SCRIPTS_DIR_REL = "tools-dist/hooks"
REGISTRATION_REL = "tools-dist/hooks/registration.template.json"
SLOT_KINDS = ("poll", "central_cron", "daily_fixed")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

HB_BEGIN = "# BEGIN GENERATED: hooks poll表 (config/hooks.yaml / tools/hooks_config.py)"
HB_END = "# END GENERATED: hooks poll表"
README_BEGIN = "<!-- BEGIN GENERATED: hooks登録表 (config/hooks.yaml / tools/hooks_config.py) -->"
README_END = "<!-- END GENERATED: hooks登録表 -->"

SCRIPT_POLL_RE = re.compile(r"poll=(\d+)秒")
# dry run ガードの正規形: HATCH_HOOK_DRY_RUN=1 で silent 即終了する。
# ${HATCH_HOOK_DRY_RUN:-0} 形（issue-watch）も許す。言及だけ・silent
# 無し・exit 無しはガードとみなさない。
DRY_RUN_GUARD_RE = re.compile(
    r'if \[ "\$\{?HATCH_HOOK_DRY_RUN(?::-0)?\}?" = "1" \]; then\s*\n'
    r'\s*silent "dry run:[^"\n]*"[^\n]*; exit 0')


def has_dry_run_guard(text: str) -> bool:
    """script 本文に dry run ガード（silent 即終了）があるか。"""
    return DRY_RUN_GUARD_RE.search(text) is not None


def _validate_slot(where: str, hid: str, slot: object) -> list[str]:
    """slot（実行時刻帯）の schema 検証。"""
    if not isinstance(slot, dict):
        return [f"{where} ({hid}): slot must be a mapping"]
    kind = slot.get("kind")
    if kind not in SLOT_KINDS:
        return [f"{where} ({hid}): slot.kind must be one of {SLOT_KINDS}"]
    errors: list[str] = []
    if kind == "central_cron":
        if not isinstance(slot.get("cron_utc"), str) \
                or not slot["cron_utc"].strip():
            errors.append(f"{where} ({hid}): slot.cron_utc required")
        if slot.get("timezone") != "UTC":
            errors.append(
                f"{where} ({hid}): slot.timezone must be 'UTC' "
                "for central_cron")
    if kind == "daily_fixed":
        if not isinstance(slot.get("timezone"), str) \
                or not slot["timezone"].strip():
            errors.append(f"{where} ({hid}): slot.timezone required")
        start, end = slot.get("window_start"), slot.get("window_end")
        for key, value in (("window_start", start), ("window_end", end)):
            # YAML で 03:00 を引用符なしで書くと数値化されるため str 必須。
            if not isinstance(value, str) or not HHMM_RE.match(value):
                errors.append(
                    f"{where} ({hid}): slot.{key} must be quoted "
                    "'HH:MM' string")
        if isinstance(start, str) and isinstance(end, str) \
                and HHMM_RE.match(start) and HHMM_RE.match(end) \
                and start >= end:
            errors.append(
                f"{where} ({hid}): slot.window_start must be before "
                "window_end (same-day window only)")
        for key in ("retry_min_interval_sec", "max_attempts"):
            value = slot.get(key)
            if not isinstance(value, int) or isinstance(value, bool) \
                    or value <= 0:
                errors.append(
                    f"{where} ({hid}): slot.{key} must be a positive int")
    return errors


def slot_label(slot: dict) -> str:
    """登録表・登録JSON用の slot 要約（決定論）。"""
    kind = slot.get("kind")
    if kind == "daily_fixed":
        return (f"毎日{slot['window_start']}-{slot['window_end']} "
                f"{slot['timezone']}（失敗時同日再試行"
                f"最大{slot['max_attempts']}回）")
    if kind == "central_cron":
        return f"中央cron {slot['cron_utc']} UTC"
    return "poll間隔"


def load_hooks(repo: Path) -> tuple[list[dict], list[str]]:
    """正本を読み、schema 検証して (hooks, errors) を返す。"""
    path = repo / CONFIG_REL
    if not path.is_file():
        return [], [f"{CONFIG_REL}: missing"]
    try:
        data = load_yaml(path) or {}
    except Exception as e:  # YAML parse error
        return [], [f"{CONFIG_REL}: YAML parse error: {e}"]
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, list) or not hooks:
        return [], [f"{CONFIG_REL}: hooks must be a non-empty list"]
    errors: list[str] = []
    seen: set[str] = set()
    for i, h in enumerate(hooks):
        where = f"{CONFIG_REL}: hooks[{i}]"
        if not isinstance(h, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        hid = h.get("id")
        if not isinstance(hid, str) or not hid:
            errors.append(f"{where}: id required")
            continue
        if hid in seen:
            errors.append(f"{where}: duplicate id {hid}")
        seen.add(hid)
        poll = h.get("poll_sec")
        if not isinstance(poll, int) or isinstance(poll, bool) or poll <= 0:
            errors.append(f"{where} ({hid}): poll_sec must be a positive int")
        script = h.get("script")
        if not isinstance(script, str) or not script:
            errors.append(f"{where} ({hid}): script required")
        elif not (repo / SCRIPTS_DIR_REL / script).is_file():
            errors.append(
                f"{where} ({hid}): script not found: {SCRIPTS_DIR_REL}/{script}")
        summary = h.get("wake_summary")
        if not isinstance(summary, str) or not summary:
            errors.append(f"{where} ({hid}): wake_summary required")
        elif "|" in summary or "\n" in summary:
            errors.append(
                f"{where} ({hid}): wake_summary must not contain '|' or newline")
        if not isinstance(h.get("monitored_by_heartbeat"), bool):
            errors.append(
                f"{where} ({hid}): monitored_by_heartbeat must be bool")
        errors.extend(_validate_slot(where, hid, h.get("slot")))
        for key in ("wake_prompt", "report_condition"):
            value = h.get(key)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{where} ({hid}): {key} required")
        prompt = h.get("wake_prompt")
        if isinstance(prompt, str) and prompt.strip() \
                and "{agent}" not in prompt:
            errors.append(
                f"{where} ({hid}): wake_prompt must contain "
                "{agent} placeholder (agent名を直書きしない)")
        # execution: local（既定）/ central（中央実行基盤。各 agent は
        # ローカル hook を維持しない）。centralized はその明示フラグで、
        # execution と食い違ったら error（正本内の矛盾を残さない）。
        execution = h.get("execution", "local")
        if execution not in ("local", "central"):
            errors.append(
                f"{where} ({hid}): execution must be 'local' or 'central'")
        centralized = h.get("centralized", False)
        if not isinstance(centralized, bool):
            errors.append(f"{where} ({hid}): centralized must be bool")
        elif centralized != (execution == "central"):
            errors.append(
                f"{where} ({hid}): centralized={centralized} conflicts "
                f"with execution={execution!r}")
        if execution == "central" and h.get("monitored_by_heartbeat"):
            errors.append(
                f"{where} ({hid}): central hook must not be "
                "monitored_by_heartbeat (local stop would false-alert)")
    return hooks, errors


def render_heartbeat_block(hooks: list[dict]) -> str:
    lines = [
        HB_BEGIN,
        "# hook id -> poll 秒。手で直さない。config/hooks.yaml を直して",
        "# tools/hooks_config.py --write で再生成する。",
        "HOOKS = {",
    ]
    for h in hooks:
        # central hook はローカルで動かないので poll表に入れない
        # （monitored_by_heartbeat: false と二重に保証する）。
        if h.get("monitored_by_heartbeat") \
                and h.get("execution", "local") != "central":
            lines.append(f'    "{h["id"]}": {h["poll_sec"]},')
    lines.append("}")
    lines.append(HB_END)
    return "\n".join(lines)


def render_readme_block(hooks: list[dict]) -> str:
    lines = [
        README_BEGIN,
        "| id | 実行 | poll | slot（実行時刻帯） | script | wake時プロンプト要旨 |",
        "|---|---|---|---|---|---|",
    ]
    for h in hooks:
        execution = h.get("execution", "local")
        # central は各 agent が登録しない旨を登録表でも分かるようにする。
        label = "central（登録しない）" if execution == "central" else "local"
        lines.append(
            f'| {h["id"]} | {label} | {h["poll_sec"]}秒 '
            f'| {slot_label(h["slot"])} | {h["script"]} '
            f'| {h["wake_summary"]} |')
    lines.append(README_END)
    return "\n".join(lines)


def _replace_block(text: str, begin: str, end: str, block: str,
                   rel: str) -> tuple[str | None, str | None]:
    """begin〜end 区間（マーカー行含む）を block に置換。無ければ error。"""
    start = text.find(begin)
    stop = text.find(end)
    if start < 0 or stop < 0 or stop < start:
        return None, f"{rel}: GENERATED markers not found"
    stop += len(end)
    return text[:start] + block + text[stop:], None


def build_registration(hooks: list[dict],
                       agent: str | None = None) -> dict:
    """登録JSON雛形（決定論）。agent 指定時は {agent} を置換する。

    register=false（central）は各 agent が登録せず、既存ローカル hook が
    あれば停止する対象。delivery 先 chat id は agent 固有のため含めない
    （登録時に各自の報告先を指定する）。
    """
    rows = []
    for h in hooks:
        execution = h.get("execution", "local")
        prompt = h["wake_prompt"]
        if agent:
            prompt = prompt.replace("{agent}", agent)
        rows.append({
            "id": h["id"],
            "register": execution != "central",
            "execution": execution,
            "poll_interval_secs": h["poll_sec"],
            "script": h["script"],
            "script_path": f"{SCRIPTS_DIR_REL}/{h['script']}",
            "slot": h["slot"],
            "slot_label": slot_label(h["slot"]),
            "wake_prompt": prompt,
            "report_condition": h["report_condition"],
            "monitored_by_heartbeat": h["monitored_by_heartbeat"],
        })
    return {
        "schema": 1,
        "generated_from": CONFIG_REL,
        "generated_by": "tools/hooks_config.py --emit-registration",
        "agent": agent,
        "placeholders": [] if agent else ["{agent}"],
        "note": ("register=true の hook だけを登録する。script 本文は "
                 "script_path のファイルをバイト同一で渡し、"
                 "poll_interval_secs と wake_prompt はこの値そのまま使う。"
                 "delivery 先は各自の報告先チャットを指定する。"
                 "register=false（central）の既存ローカル hook は停止する。"),
        "hooks": rows,
    }


def render_registration(hooks: list[dict],
                        agent: str | None = None) -> str:
    return json.dumps(build_registration(hooks, agent),
                      ensure_ascii=False, indent=2) + "\n"


def _targets(repo: Path, hooks: list[dict]):
    return [
        (HEARTBEAT_REL, HB_BEGIN, HB_END, render_heartbeat_block(hooks)),
        (README_REL, README_BEGIN, README_END, render_readme_block(hooks)),
    ]


def check_hooks(repo: Path) -> list[str]:
    """正本と生成物・script ヘッダの乖離を列挙する。空なら一致。"""
    repo = Path(repo)
    hooks, errors = load_hooks(repo)
    if errors:
        return errors
    for rel, begin, end, block in _targets(repo, hooks):
        path = repo / rel
        if not path.is_file():
            errors.append(f"{rel}: missing")
            continue
        text = path.read_text(encoding="utf-8")
        replaced, err = _replace_block(text, begin, end, block, rel)
        if err:
            errors.append(err)
        elif replaced != text:
            errors.append(
                f"{rel}: GENERATED区間が {CONFIG_REL} と不一致"
                "（tools/hooks_config.py --write で再生成）")
    reg_path = repo / REGISTRATION_REL
    if not reg_path.is_file():
        errors.append(f"{REGISTRATION_REL}: missing"
                      "（tools/hooks_config.py --write で生成）")
    elif reg_path.read_text(encoding="utf-8") != render_registration(hooks):
        errors.append(
            f"{REGISTRATION_REL}: {CONFIG_REL} と不一致"
            "（tools/hooks_config.py --write で再生成）")
    for h in hooks:
        rel = f"{SCRIPTS_DIR_REL}/{h['script']}"
        text = (repo / rel).read_text(encoding="utf-8")
        m = SCRIPT_POLL_RE.search(text)
        if m is None:
            errors.append(f"{rel}: ヘッダに poll=<秒>秒 表記が無い")
        elif int(m.group(1)) != h["poll_sec"]:
            errors.append(
                f"{rel}: ヘッダ poll={m.group(1)}秒 が正本 "
                f"{h['poll_sec']}秒 と不一致")
        if not has_dry_run_guard(text):
            errors.append(
                f"{rel}: HATCH_HOOK_DRY_RUN ガードが無い"
                "（dry run 時に silent で即終了すること）")
    return errors


def _write_text_atomic(path: Path, text: str) -> None:
    """生成物は atomic_write で置換（途中クラッシュで半端な書込を残さない）。"""
    path = Path(path)
    mode = path.stat().st_mode & 0o777 if path.is_file() else None
    atomic_write(path, text.encode("utf-8"), mode)


def write_hooks(repo: Path) -> list[str]:
    """生成区間を再生成する。変更した相対パス一覧を返す。"""
    repo = Path(repo)
    hooks, errors = load_hooks(repo)
    if errors:
        raise ValueError("; ".join(errors))
    changed = []
    for rel, begin, end, block in _targets(repo, hooks):
        path = repo / rel
        text = path.read_text(encoding="utf-8")
        replaced, err = _replace_block(text, begin, end, block, rel)
        if err:
            raise ValueError(err)
        if replaced != text:
            _write_text_atomic(path, replaced)
            changed.append(rel)
    reg_path = repo / REGISTRATION_REL
    rendered = render_registration(hooks)
    if not reg_path.is_file() \
            or reg_path.read_text(encoding="utf-8") != rendered:
        _write_text_atomic(reg_path, rendered)
        changed.append(REGISTRATION_REL)
    return changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="config/hooks.yaml 正本から生成・検証")
    ap.add_argument("--repo", default=".")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="検証のみ（既定）")
    mode.add_argument("--write", action="store_true", help="生成区間を再生成")
    mode.add_argument("--emit-registration", action="store_true",
                      help="登録JSON雛形を出す（既定 stdout）")
    ap.add_argument("--agent", default=None,
                    help="--emit-registration 時に {agent} を置換する agent 名")
    ap.add_argument("--out", default=None,
                    help="--emit-registration の出力先（既定 stdout）")
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    if args.emit_registration:
        hooks, errors = load_hooks(repo)
        if errors:
            for e in errors:
                print(f"ERROR {e}", file=sys.stderr)
            return 1
        rendered = render_registration(hooks, args.agent)
        if args.out:
            _write_text_atomic(Path(args.out), rendered)
            print(f"hooks_config: wrote {args.out}")
        else:
            sys.stdout.write(rendered)
        return 0
    if args.write:
        try:
            changed = write_hooks(repo)
        except ValueError as e:
            print(f"hooks_config: {e}")
            return 1
        print("hooks_config: wrote " + (", ".join(changed) if changed
                                        else "(no change)"))
        return 0
    errors = check_hooks(repo)
    for e in errors:
        print(f"ERROR {e}")
    print(f"hooks_config: {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
