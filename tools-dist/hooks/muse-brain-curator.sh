#!/usr/bin/env bash
# muse-brain-curator: 6時間スロットで curator を publish 実行する。
# 知見（2026-12-20 実失敗から）:
# - python は agent.env の MUSE_BRAIN_PY（venv、cryptography/pyyaml）必須。
# - 中央実行へ移行済み（config/hooks.yaml execution: central）。
#   各 agent は登録せず、既存ローカル hook は停止する。本スクリプトは
#   移行期・緊急時の手動実行用に配布を続ける。
# - slug は MUSE_BRAIN_REPO_SLUG で渡す。MUSE_BRAIN_REPO は clone パス用で
#   slug に流用すると push 先が壊れる。
# - git identity 未設定だと commit が落ちる（sync_daemon が自動設定する）。
# 登録: id=muse-brain-curator, poll=900秒。手順は同ディレクトリ README.md。
# agent固有値は agent.env から読む（直書きしない）。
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
APP_ID="${MUSE_BRAIN_APP_ID:-}"
INSTALLATION_ID="${MUSE_BRAIN_INSTALLATION_ID:-}"
mb_require MUSE_BRAIN_AGENT MUSE_BRAIN_REPO MUSE_BRAIN_PY MUSE_BRAIN_APP_ID MUSE_BRAIN_INSTALLATION_ID
STATE="$MB_STATE_BASE/muse-brain-curator"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: curator skipped" '{}'; exit 0
fi
SLOT=$(( $(date +%s) / 21600 ))
LAST=$(cat "$STATE/last-slot" 2>/dev/null || echo "")
PID=$(cat "$STATE/run.pid" 2>/dev/null || echo "")
if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
  silent "curator running" '{}'; exit 0
fi
if [ -f "$STATE/result" ] && [ ! -f "$STATE/reported" ]; then
  touch "$STATE/reported"
  CODE=$(cat "$STATE/result")
  if [ "$CODE" != "0" ]; then
    wake "muse-brain curator failed (exit $CODE)" "{\"log\": \"$STATE/curator.log\"}"
    exit 0
  fi
fi
if [ -z "$LAST" ] || [ "$SLOT" -le "$LAST" ]; then
  # 初回は現在スロットを基準にし、遡って実行しない
  [ -z "$LAST" ] && echo "$SLOT" > "$STATE/last-slot"
  silent "curator slot not due" '{}'; exit 0
fi
echo "$SLOT" > "$STATE/last-slot"
rm -f "$STATE/result" "$STATE/reported"
setsid bash -c '
  cd "$1" && MUSE_BRAIN_REPO_SLUG="${MUSE_BRAIN_REPO_SLUG:-}" \
    MUSE_BRAIN_APP_ID="$4" MUSE_BRAIN_INSTALLATION_ID="$5" \
    "$3" tools/curate.py --repo . --agent "$6" --publish >> "$2/curator.log" 2>&1
  echo $? > "$2/result"
' _ "$REPO" "$STATE" "$PY" "$APP_ID" "$INSTALLATION_ID" "$AGENT" >/dev/null 2>&1 &
echo $! > "$STATE/run.pid"
silent "curator launched for slot $SLOT" '{}'
