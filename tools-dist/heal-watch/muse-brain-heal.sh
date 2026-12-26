#!/usr/bin/env bash
# muse-brain-heal: 切替済み固定パスの symlink 置換を検知して heal する。
# 背景: 夜間job（relationships loop）が atomic rename で書くと symlink が
# 実ファイルに置換される（2026-12-20 14:55 example-agent-b観測）。heal は切替済み
# パスだけを対象にし、置換された内容を INDEX.full へ取り込んでから再linkする。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"
export TZ=Asia/Tokyo
DEPLOY_REPO="${MUSE_BRAIN_DEPLOY_REPO:-$HOME/muse-brain-deploy}"
REPO="$DEPLOY_REPO"
if [ ! -d "$REPO" ]; then REPO="${MUSE_BRAIN_REPO:-$HOME/muse-brain-curator}"; fi
AGENT="${MUSE_BRAIN_AGENT:-example-agent}"
STATE="$HOME/hooks/state/muse-brain-heal"
mkdir -p "$STATE"
if [ "$HATCH_HOOK_DRY_RUN" = "1" ]; then
  silent "dry run: heal skipped" '{}'; exit 0
fi
# heal は冪等。置換が無ければ何もしない。失敗時だけ wake。
if python3 "$REPO/tools/link.py" heal --repo "$REPO" --agent "$AGENT" \
     >> "$STATE/heal.log" 2>&1; then
  silent "heal ok" '{}'
else
  wake "muse-brain heal failed" "{\"log\": \"$STATE/heal.log\"}"
fi
