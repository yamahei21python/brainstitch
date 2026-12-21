#!/usr/bin/env bash
# muse-brain-night-sync: 夜間1回の自動同期。
# repo pull → render → heal（symlink修復）→ コアファイル差分検知。
# コアファイル（AGENTS/MEMORY/USER/TOOLS/SOUL/IDENTITY）はシェル書込禁止のため
# 差分があれば agent を wake し、write ツールで同期させる。
# ログ系（decisions/、日次ログ）は同期対象外。
# 登録: id=muse-brain-night-sync, poll=3600秒。固定時刻帯・再試行の
# スロット判定は tools/night_sync.py が config/hooks.yaml の slot 定義で
# 行う（失敗時は slot を消費せず同日再試行、最終失敗のみ wake）。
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
STATE="$MB_STATE_BASE/muse-brain-night-sync"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: night-sync skipped" '{}'; exit 0
fi
# スロット判定・再試行は night_sync.py 側（state は $STATE 配下）。
[ -n "${MUSE_BRAIN_REPO_SLUG:-}" ] && export MUSE_BRAIN_REPO_SLUG
OUT=$(MUSE_BRAIN_APP_ID="$APP_ID" \
  MUSE_BRAIN_INSTALLATION_ID="$INSTALLATION_ID" \
  "$PY" "$REPO/tools/night_sync.py" --repo "$REPO" --agent "$AGENT" \
    --state-dir "$STATE" \
  2>>"$STATE/night-sync.log")
echo "$OUT" >> "$STATE/night-sync.log"
if echo "$OUT" | grep -q '"needs_agent": true'; then
  wake "muse-brain night-sync: 差分または失敗（要確認）" \
    "{\"log\": \"$STATE/night-sync.log\", \"result\": $OUT}"
else
  silent "night-sync ok" '{}'
fi
