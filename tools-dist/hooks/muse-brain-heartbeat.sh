#!/usr/bin/env bash
# muse-brain-heartbeat: 各hookのpoll停止を検知してagentをwake。
# VM再構築等でhookが止まっても気づけるようにする。最終実行時刻は
# ~/hooks/logs/<id>.jsonl から読み、状態は
# ~/hooks/state/muse-brain-heartbeat/heartbeat.json に記録。
# 登録: id=muse-brain-heartbeat, poll=900秒。手順は同ディレクトリ README.md。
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
REPO="${MUSE_BRAIN_REPO:-}"
PY="${MUSE_BRAIN_PY:-}"
mb_require MUSE_BRAIN_REPO MUSE_BRAIN_PY
STATE="$MB_STATE_BASE/muse-brain-heartbeat"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: heartbeat skipped" '{}'; exit 0
fi
OUT=$("$PY" "$REPO/tools/heartbeat.py" 2>>"$STATE/heartbeat.log")
echo "$OUT" >> "$STATE/heartbeat.log"
if echo "$OUT" | grep -q '"needs_agent": true'; then
  wake "muse-brain heartbeat: hook poll停止を検知" \
    "{\"log\": \"$STATE/heartbeat.log\", \"result\": $OUT}"
else
  silent "heartbeat ok" '{}'
fi
