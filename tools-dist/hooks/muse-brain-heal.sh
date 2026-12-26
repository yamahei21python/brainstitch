#!/usr/bin/env bash
# muse-brain-heal: 切替済み固定パスの symlink 置換を検知して heal する。
# 背景: 夜間job（relationships loop）が atomic rename で書くと symlink が
# 実ファイルに置換される（2026-12-20 14:55 example-agent-b観測）。
# 知見: python は agent.env の MUSE_BRAIN_PY（venv）必須
# （cryptography/pyyaml は system python に無い）。
# 登録: id=muse-brain-heal, poll=300秒。手順は同ディレクトリ README.md。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"
export TZ=Asia/Tokyo
# --- agent.env ローダは共通ファイルに集約（agent_env_loader.sh）---
_mb_loader="$(dirname "$0")/agent_env_loader.sh"
[ -f "$_mb_loader" ] || _mb_loader="$HOME/hooks/scripts/agent_env_loader.sh"
if [ -f "$_mb_loader" ]; then
  source "$_mb_loader"
else
  wake "muse-brain hook配置不足: agent_env_loader.sh が見つからない" \
    '{"missing": "agent_env_loader.sh"}'
  exit 0
fi
AGENT="${MUSE_BRAIN_AGENT:-}"
REPO="${MUSE_BRAIN_REPO:-}"
PY="${MUSE_BRAIN_PY:-}"
mb_require MUSE_BRAIN_AGENT MUSE_BRAIN_REPO MUSE_BRAIN_PY
# 受信用 deploy clone（origin/main 専用）。authoring clone の dirty/ahead と独立。
DEPLOY_REPO="${MUSE_BRAIN_DEPLOY_REPO:-$HOME/muse-brain-deploy}"
STATE="$MB_STATE_BASE/muse-brain-heal"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: heal skipped" '{}'; exit 0
fi
# 変更検知で自動 pull（2026-12-25 本人指示）: heal の poll=300秒に
# 相乗りし、fetch は auto_pull.py 側で3600秒スロットル（失敗時900秒）。
# clean かつ ff-only 可能な時だけ pull→render し、後続の script-sync /
# drift-check が新 HEAD で照合する。dirty・分岐時は pull せず wake
# （同一 signature の再通知は auto_pull.py 側で6時間抑止）。fetch 失敗
# は unknown で無音。auto_pull.py が無い旧 clone では何もしない。
_pull_json="$STATE/auto-pull.json"
if [ -f "$REPO/tools/auto_pull.py" ]; then
  "$PY" "$REPO/tools/auto_pull.py" --repo "$REPO" --agent "$AGENT" \
    --home "$HOME" --state "$MB_STATE_BASE/auto-pull" \
    > "$_pull_json" 2>> "$STATE/heal.log" \
    || echo '{"needs_agent": false, "action": "unknown", "reason": "auto-pull-error"}' > "$_pull_json"
else
  echo '{"needs_agent": false, "action": "unknown", "reason": "auto_pull.py が無い"}' > "$_pull_json"
fi
_pull_wake=""
if grep -q '"needs_agent": true' "$_pull_json"; then
  _pull_wake="$(cat "$_pull_json")"
fi
# heal は冪等。置換が無ければ何もしない。失敗時だけ wake。
# content-sync対象のコアファイル書込は runtime 禁止のため skip-protected になる
# （link.py が捕捉し全体は落とさない）。同期は agent の write ツールで行う。
# deploy clone 未作成の単一clone環境では authoring clone へフォールバック
# （分離移行手順は docs/change-control.md）。
HEAL_REPO="$DEPLOY_REPO"
if [ ! -d "$HEAL_REPO" ]; then
  echo "deploy clone missing: $HEAL_REPO (fallback to $REPO)" >> "$STATE/heal.log"
  HEAL_REPO="$REPO"
fi
_heal_ok=1
"$PY" "$HEAL_REPO/tools/link.py" heal --repo "$HEAL_REPO" --agent "$AGENT" \
  >> "$STATE/heal.log" 2>&1 || _heal_ok=0
# heal前倒し（2026-12-25）: agent固有の再設置試行は
# ~/hooks/scripts/local-heal.sh があれば5分周期でここからも呼ぶ
# （例: 掲示板service/tunnelのrestart試行。throttleはlocal-heal側）。
# 失敗してもここでは wake しない。報告は各watchの30分ルール集約
# （tools/outage_gate.py）に任せ、発生・復旧の都度報告を避ける。
# silent/wake は exit するため、必ずその前に呼ぶこと。
_local_heal="$HOME/hooks/scripts/local-heal.sh"
if [ -x "$_local_heal" ]; then
  bash "$_local_heal" >> "$STATE/heal.log" 2>&1 || true
fi
# 同期自動化（2026-12-25）: 配布スクリプトの hash 照合・原子配置と
# hook登録整合チェック。差分配置・登録乖離・正本異常の時だけ wake する
# （乖離・異常は同一内容の再通知を signature で抑止）。配置物の自己置換は
# 原子 rename のため実行中プロセスに影響せず次回 poll から効く。
_sync_sh="$(dirname "$0")/muse-brain-script-sync.sh"
[ -f "$_sync_sh" ] || _sync_sh="$HOME/hooks/scripts/muse-brain-script-sync.sh"
[ -f "$_sync_sh" ] || _sync_sh="$REPO/tools-dist/hooks/muse-brain-script-sync.sh"
_sync_json="$STATE/script-sync.json"
if [ -f "$_sync_sh" ]; then
  bash "$_sync_sh" > "$_sync_json" 2>> "$STATE/heal.log" || true
else
  echo '{"scripts":{"synced":[],"errors":["muse-brain-script-sync.sh が無い"]},"registration":{"ok":false,"diffs":[]}}' > "$_sync_json"
fi
_sync_wake="$("$PY" - "$_sync_json" "$STATE/script-sync.signature" <<'PYEOF'
import hashlib, json, sys
from pathlib import Path
try:
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
except Exception:
    data = {"scripts": {"errors": ["script-sync JSON 解析失敗"]},
            "registration": {"ok": False, "diffs": []}}
synced = data.get("scripts", {}).get("synced") or []
problems = (data.get("scripts", {}).get("errors") or []) + \
    (data.get("registration", {}).get("diffs") or [])
sig = hashlib.sha256("\n".join(sorted(problems)).encode()).hexdigest()
sig_path = Path(sys.argv[2])
prev = sig_path.read_text(encoding="utf-8").strip() if sig_path.exists() else ""
sig_path.write_text(sig + "\n", encoding="utf-8")
if synced or (problems and sig != prev):
    print(json.dumps({"synced": synced, "problems": problems},
                     ensure_ascii=False))
PYEOF
)"
# 乖離検知（2026-12-25）: HEAD vs origin/main・dirty・symlink3点・
# home MEMORY vs build 生成物を照合する（配布スクリプト hash は上記
# script-sync の担当で重複検査しない）。乖離時のみ wake し、同一
# signature の再通知は drift_check.py 側で抑止する（既定6時間）。
_drift_sh="$(dirname "$0")/muse-brain-drift-check.sh"
[ -f "$_drift_sh" ] || _drift_sh="$HOME/hooks/scripts/muse-brain-drift-check.sh"
[ -f "$_drift_sh" ] || _drift_sh="$REPO/tools-dist/hooks/muse-brain-drift-check.sh"
_drift_json="$STATE/drift-check.json"
if [ -f "$_drift_sh" ]; then
  bash "$_drift_sh" > "$_drift_json" 2>> "$STATE/heal.log" || true
else
  echo '{"needs_agent": false, "drift": [], "unknown": ["drift-check.sh が無い"]}' > "$_drift_json"
fi
_drift_wake=""
if grep -q '"needs_agent": true' "$_drift_json"; then
  _drift_wake="$(cat "$_drift_json")"
fi
# status 定期報告（2026-12-26）: desired は deploy clone のローカル生成、
# status は POST /v1/status へ送る。pull/materialize 直後と各 poll の両方で
# 呼ぶ。desired_commit（HEAD）+ core_hashes が同一なら送信抑制（state は
# heartbeat と共有）。失敗は次回リトライし、連続失敗で needs_agent=true。
_status_json="$STATE/status-report.json"
_status_tool_repo="$HEAL_REPO"
[ -f "$_status_tool_repo/tools/status_report.py" ] || _status_tool_repo="$REPO"
if [ -f "$_status_tool_repo/tools/status_report.py" ]; then
  "$PY" "$_status_tool_repo/tools/status_report.py" \
    --state "$MB_STATE_BASE/status-report" \
    > "$_status_json" 2>> "$STATE/heal.log" || true
else
  echo '{"needs_agent": false, "action": "skipped", "reason": "status_report.py が無い"}' > "$_status_json"
fi
_status_wake=""
if grep -q '"needs_agent": true' "$_status_json"; then
  _status_wake="$(cat "$_status_json")"
fi
if [ "$_heal_ok" = "0" ]; then
  wake "muse-brain heal failed" "{\"log\": \"$STATE/heal.log\", \"auto_pull\": ${_pull_wake:-null}, \"script_sync\": ${_sync_wake:-null}, \"drift\": ${_drift_wake:-null}, \"status_report\": ${_status_wake:-null}}"
elif [ -n "$_pull_wake" ] || [ -n "$_sync_wake" ] || [ -n "$_drift_wake" ] || [ -n "$_status_wake" ]; then
  wake "muse-brain 同期乖離（auto-pull/script-sync/drift-check/status-report）" \
    "{\"auto_pull\": ${_pull_wake:-null}, \"script_sync\": ${_sync_wake:-null}, \"drift\": ${_drift_wake:-null}, \"status_report\": ${_status_wake:-null}}"
else
  silent "heal ok" '{}'
fi
