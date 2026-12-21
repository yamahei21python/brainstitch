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
# --- agent.env ローダ（全配布スクリプト共通・バイト同一。#49）---
# agent固有値（agent名・cloneパス・venv・App ID等）は直書きせず、
# 環境変数 > agent.env（既定 ~/.config/muse-brain/agent.env、
# $MUSE_BRAIN_ENV_FILE で変更可）から読む。KEY=VALUE のみ解釈し
# （source しない）、先頭 ~/ と $HOME/ だけ展開する。
_mb_env_file="${MUSE_BRAIN_ENV_FILE:-$HOME/.config/muse-brain/agent.env}"
if [ -f "$_mb_env_file" ]; then
  while IFS='=' read -r _mb_key _mb_val || [ -n "$_mb_key" ]; do
    _mb_key="${_mb_key#export }"
    _mb_key="${_mb_key//[[:space:]]/}"
    case "$_mb_key" in
      MUSE_BRAIN_AGENT|MUSE_BRAIN_REPO|MUSE_BRAIN_PY|MUSE_BRAIN_APP_ID|\
MUSE_BRAIN_INSTALLATION_ID|MUSE_BRAIN_REPO_SLUG|MUSE_BRAIN_WATCH_ISSUES|\
MUSE_BRAIN_SNAPSHOT_PY|MUSE_BRAIN_SNAPSHOT_LOG|MUSE_BRAIN_STATE_DIR|\
MUSE_BRAIN_ISSUE_WATCH_STATE|MUSE_MAIL_BIN) ;;
      *) continue ;;
    esac
    [ -n "${!_mb_key:-}" ] && continue
    _mb_val="${_mb_val%$'\r'}"
    case "$_mb_val" in
      \"*\") _mb_val="${_mb_val:1:-1}" ;;
      \'*\') _mb_val="${_mb_val:1:-1}" ;;
    esac
    case "$_mb_val" in
      "~/"*) _mb_val="$HOME/${_mb_val:2}" ;;
      '$HOME/'*) _mb_val="$HOME/${_mb_val:6}" ;;
    esac
    printf -v "$_mb_key" '%s' "$_mb_val"
    export "$_mb_key"
  done < "$_mb_env_file"
fi
unset _mb_env_file _mb_key _mb_val
MB_STATE_BASE="${MUSE_BRAIN_STATE_DIR:-$HOME/hooks/state}"
# 必須設定が無ければ誤agent・誤パスで実行せず wake して止まる。
mb_require() {
  local _missing="" _k
  for _k in "$@"; do
    [ -n "${!_k:-}" ] || _missing="$_missing $_k"
  done
  if [ -n "$_missing" ]; then
    wake "muse-brain hook設定不足:${_missing}（agent.envを確認）" \
      "{\"missing\": \"$_missing\"}"
    exit 0
  fi
}
# --- agent.env ローダここまで ---
AGENT="${MUSE_BRAIN_AGENT:-}"
REPO="${MUSE_BRAIN_REPO:-}"
PY="${MUSE_BRAIN_PY:-}"
APP_ID="${MUSE_BRAIN_APP_ID:-}"
INSTALLATION_ID="${MUSE_BRAIN_INSTALLATION_ID:-}"
mb_require MUSE_BRAIN_AGENT MUSE_BRAIN_REPO MUSE_BRAIN_PY MUSE_BRAIN_APP_ID MUSE_BRAIN_INSTALLATION_ID
STATE="$MB_STATE_BASE/muse-brain-curator"
mkdir -p "$STATE"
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
