#!/usr/bin/env bash
# muse-brain-drift-check: clone/home の乖離検知（HEAD vs origin/main・
# dirty・symlink3点・home MEMORY vs build 生成物）。本体は repo の
# tools/drift_check.py。結果JSONを stdout に出す。配布スクリプト
# hash 照合は script-sync の担当で、ここでは重複検査しない。
# 単独 hook ではなく muse-brain-heal（poll=300秒）から呼ばれる。
# 手動実行も可: bash ~/hooks/scripts/muse-brain-drift-check.sh
set -uo pipefail
# wake/silent は呼出側（heal）の runtime が定義する。単独実行時は
# 未定義でも落ちないよう、mb_require 用の最小 wake を用意する。
type wake >/dev/null 2>&1 || wake() { echo "wake: $1 $2" >&2; }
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
exec "$PY" "$REPO/tools/drift_check.py" --repo "$REPO" \
  --agent "$AGENT" --home "$HOME" \
  --state "$MB_STATE_BASE/drift-check"
