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
APP_ID="${MUSE_BRAIN_APP_ID:-}"
INSTALLATION_ID="${MUSE_BRAIN_INSTALLATION_ID:-}"
mb_require MUSE_BRAIN_AGENT MUSE_BRAIN_REPO MUSE_BRAIN_PY MUSE_BRAIN_APP_ID MUSE_BRAIN_INSTALLATION_ID
STATE="$MB_STATE_BASE/muse-brain-night-sync"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: night-sync skipped" '{}'; exit 0
fi
# 受信用 deploy clone（origin/main 専用）。authoring clone の dirty/ahead と独立。
DEPLOY_REPO="${MUSE_BRAIN_DEPLOY_REPO:-$HOME/muse-brain-deploy}"
# deploy clone 未作成の単一clone環境では authoring clone へフォールバック
# （分離移行手順は docs/change-control.md）。
if [ ! -d "$DEPLOY_REPO" ]; then
  echo "deploy clone missing: $DEPLOY_REPO (fallback to $REPO)" >> "$STATE/night-sync.log"
  DEPLOY_REPO="$REPO"
fi
# スロット判定・再試行は night_sync.py 側（state は $STATE 配下）。
[ -n "${MUSE_BRAIN_REPO_SLUG:-}" ] && export MUSE_BRAIN_REPO_SLUG
OUT=$(MUSE_BRAIN_APP_ID="$APP_ID" \
  MUSE_BRAIN_INSTALLATION_ID="$INSTALLATION_ID" \
  "$PY" "$DEPLOY_REPO/tools/night_sync.py" --repo "$DEPLOY_REPO" --agent "$AGENT" \
    --state-dir "$STATE" \
  2>>"$STATE/night-sync.log")
echo "$OUT" >> "$STATE/night-sync.log"
if echo "$OUT" | grep -q '"needs_agent": true'; then
  wake "muse-brain night-sync: 差分または失敗（要確認）" \
    "{\"log\": \"$STATE/night-sync.log\", \"result\": $OUT}"
else
  silent "night-sync ok" '{}'
fi
