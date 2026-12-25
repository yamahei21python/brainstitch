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
