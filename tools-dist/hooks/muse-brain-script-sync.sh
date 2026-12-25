#!/usr/bin/env bash
# muse-brain-script-sync: 配布スクリプト同期＋hook登録整合チェック。
# tools-dist/hooks/（正本）と ~/hooks/scripts/（配置物）を sha256 照合し、
# 差分は旧版退避のうえ原子配置する（自己置換は次回実行から効く）。
# 本体は repo の tools/script_sync.py。結果JSONを stdout に出す。
# 単独 hook ではなく muse-brain-heal（poll=300秒）から呼ばれる。
# 手動実行も可: bash ~/hooks/scripts/muse-brain-script-sync.sh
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
REPO="${MUSE_BRAIN_REPO:-}"
PY="${MUSE_BRAIN_PY:-}"
mb_require MUSE_BRAIN_REPO MUSE_BRAIN_PY
exec "$PY" "$REPO/tools/script_sync.py" --repo "$REPO" \
  --dest "${MUSE_BRAIN_HOOKS_SCRIPTS:-$HOME/hooks/scripts}" \
  --state "$MB_STATE_BASE/script-sync"
