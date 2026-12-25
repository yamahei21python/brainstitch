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
STATE="$MB_STATE_BASE/muse-brain-heal"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: heal skipped" '{}'; exit 0
fi
# heal は冪等。置換が無ければ何もしない。失敗時だけ wake。
# content-sync対象のコアファイル書込は runtime 禁止のため skip-protected になる
# （link.py が捕捉し全体は落とさない）。同期は agent の write ツールで行う。
if "$PY" "$REPO/tools/link.py" heal --repo "$REPO" --agent "$AGENT" \
     >> "$STATE/heal.log" 2>&1; then
  silent "heal ok" '{}'
else
  wake "muse-brain heal failed" "{\"log\": \"$STATE/heal.log\"}"
fi
