#!/usr/bin/env bash
# muse-brain-phase05-snapshot: 固定パスの hash/size/mtime を毎時記録する。
# 夜間jobの書込様式（atomic rename か通常書込か）と symlink 生存の観測用。
# snapshot.py は同梱配布物。配置先は agent.env の
# MUSE_BRAIN_SNAPSHOT_PY で指定でき、未指定時は hooks 配置先
# （~/hooks/scripts/snapshot.py）→ repo 内 tools-dist/hooks/ の順に探す。
# 登録: id=muse-brain-phase05-snapshot, poll=3600秒。手順は README.md。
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
SNAP="${MUSE_BRAIN_SNAPSHOT_PY:-}"
if [ -z "$SNAP" ]; then
  for _cand in "$HOME/hooks/scripts/snapshot.py" \
      "${MUSE_BRAIN_REPO:-}/tools-dist/hooks/snapshot.py"; do
    if [ -f "$_cand" ]; then SNAP="$_cand"; break; fi
  done
  unset _cand
fi
STATE="$MB_STATE_BASE/muse-brain-phase05-snapshot"
LOG="${MUSE_BRAIN_SNAPSHOT_LOG:-$STATE/snapshot.log}"
mkdir -p "$STATE" "$(dirname "$LOG")"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: snapshot skipped" '{}'; exit 0
fi
if [ -z "$SNAP" ] || [ ! -f "$SNAP" ]; then
  wake "phase05 snapshot.py not found" "{\"path\": \"$SNAP\"}"; exit 0
fi
if python3 "$SNAP" take >> "$LOG" 2>&1; then
  silent "snapshot taken" '{}'
else
  wake "phase05 snapshot failed" "{\"log\": \"$LOG\"}"
fi
