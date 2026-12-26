#!/usr/bin/env bash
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
      MUSE_BRAIN_AGENT|MUSE_BRAIN_REPO|MUSE_BRAIN_AUTHORING_REPO|\
MUSE_BRAIN_DEPLOY_REPO|MUSE_BRAIN_PY|MUSE_BRAIN_APP_ID|\
MUSE_BRAIN_INSTALLATION_ID|MUSE_BRAIN_KEY_FILE|MUSE_BRAIN_API_BASE|\
MUSE_BRAIN_TOKEN_FILE|MUSE_BRAIN_CACHE_DIR|MUSE_BRAIN_REPO_SLUG|\
MUSE_BRAIN_WATCH_ISSUES|\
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
