#!/usr/bin/env bash
# muse-brain-heartbeat: 各hookのpoll停止を検知してagentをwake。
# VM再構築等でhookが止まっても気づけるようにする。最終実行時刻は
# ~/hooks/logs/<id>.jsonl から読み、状態は
# ~/hooks/state/muse-brain-heartbeat/heartbeat.json に記録。
# 登録: id=muse-brain-heartbeat, poll=900秒。手順は同ディレクトリ README.md。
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
