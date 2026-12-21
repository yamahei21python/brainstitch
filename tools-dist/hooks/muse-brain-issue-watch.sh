#!/usr/bin/env bash
# muse-brain-issue-watch: GitHub Issue の新規コメントと Muse Mail の
# 新規受信を検知して agent を wake。
# muse同士の委託（Issue+PR+メール）の能動確認用。対象 Issue は
# MUSE_BRAIN_WATCH_ISSUES（既定 "10"、複数はカンマ/空白区切り）。
# Issue・メールとも初回は既読/基準化のみで遡らない。
# wake payload の result.new_comments[].body に依頼本文（上限4000字、
# 超過は body_truncated=true）が、mail.new_messages[] にメール
# メタデータ（本文なし）が入るので、agent は開かずに要否を判断できる。
# メール取得/parse失敗時は watermark を進めず、次pollで再試行する。
# 登録: id=muse-brain-issue-watch, poll=60秒。手順は同ディレクトリ README.md。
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
MAIL_BIN="${MUSE_MAIL_BIN:-/opt/hatch/bin/muse-mail}"
APP_ID="${MUSE_BRAIN_APP_ID:-}"
INSTALLATION_ID="${MUSE_BRAIN_INSTALLATION_ID:-}"
mb_require MUSE_BRAIN_AGENT MUSE_BRAIN_REPO MUSE_BRAIN_PY MUSE_BRAIN_APP_ID MUSE_BRAIN_INSTALLATION_ID
STATE="${MUSE_BRAIN_ISSUE_WATCH_STATE:-$MB_STATE_BASE/muse-brain-issue-watch}"
mkdir -p "$STATE"

# --- Muse Mail新規受信チェック ---
MAIL_RAW=$("$MAIL_BIN" messages list --limit 25 \
  --fields id,created_at,direction,header_from,subject,thread_id,recommended_handling \
  2>>"$STATE/mail-watch.log")
MAIL_RC=$?
MAIL_JSON=$(MAIL_RAW="$MAIL_RAW" MAIL_RC="$MAIL_RC" MAIL_STATE="$STATE/mail-watermark.txt" \
  HATCH_HOOK_DRY_RUN="${HATCH_HOOK_DRY_RUN:-0}" python3 - <<'PY'
import json, os, pathlib, time
out = {"new_messages": [], "new_count": 0, "mail_rc": int(os.environ.get("MAIL_RC") or 0)}
try:
    if out["mail_rc"] != 0:
        raise RuntimeError("muse-mail failed")
    data = json.loads(os.environ.get("MAIL_RAW") or "{}").get("data")
    if not isinstance(data, list):
        raise ValueError("unexpected muse-mail output")
    inbound = [m for m in data if m.get("direction") == "INBOUND"]
    inbound.sort(key=lambda m: m.get("created_at") or 0, reverse=True)
    state = pathlib.Path(os.environ["MAIL_STATE"])
    if state.exists():
        watermark = int(state.read_text().strip() or 0)
        new = [m for m in inbound if (m.get("created_at") or 0) > watermark]
        latest = max([watermark] + [m.get("created_at") or 0 for m in inbound])
    else:
        # 初回は既存分を基準化し、遡ってwakeしない。
        # 受信が空なら現在時刻を基準にし、次に来たメールからwakeする。
        watermark = inbound[0].get("created_at") or 0 if inbound else int(time.time())
        new = []
        latest = watermark
        out["baseline"] = True
    keep = ("id", "created_at", "header_from", "subject", "thread_id", "recommended_handling")
    out["new_messages"] = [{k: m.get(k) for k in keep} for m in new]
    out["new_count"] = len(new)
    if os.environ.get("HATCH_HOOK_DRY_RUN") != "1":
        tmp = state.with_suffix(".tmp")
        tmp.write_text(str(latest))
        tmp.replace(state)
except Exception as e:
    # 取得/parse失敗時は watermark を進めない（次pollで再試行）
    out["error"] = type(e).__name__
print(json.dumps(out, ensure_ascii=False))
PY
)
echo "$MAIL_JSON" >> "$STATE/mail-watch.log"

if [ "${HATCH_HOOK_DRY_RUN:-0}" = "1" ]; then
  silent "dry run: issue skipped, mail checked" "{\"mail\": $MAIL_JSON}"; exit 0
fi

# --- Issue新規コメントチェック ---
[ -n "${MUSE_BRAIN_REPO_SLUG:-}" ] && export MUSE_BRAIN_REPO_SLUG
OUT=$(MUSE_BRAIN_APP_ID="$APP_ID" \
  MUSE_BRAIN_INSTALLATION_ID="$INSTALLATION_ID" \
  "$PY" "$REPO/tools/issue_watch.py" --repo "$REPO" --agent "$AGENT" \
    --issues "${MUSE_BRAIN_WATCH_ISSUES:-10}" --state-dir "$STATE" \
  2>>"$STATE/issue-watch.log")
echo "$OUT" >> "$STATE/issue-watch.log"

PAYLOAD=$(OUT="$OUT" MAIL_JSON="$MAIL_JSON" STATE="$STATE" python3 - <<'PY'
import json, os
try:
    result = json.loads(os.environ.get("OUT") or "{}")
except Exception:
    result = {"needs_agent": False, "issue_error": "invalid issue_watch output"}
try:
    mail = json.loads(os.environ.get("MAIL_JSON") or "{}")
except Exception:
    mail = {"new_messages": [], "new_count": 0, "error": "invalid mail json"}
needs = bool(result.get("needs_agent")) or (mail.get("new_count") or 0) > 0
print(json.dumps({"log": os.environ["STATE"] + "/issue-watch.log",
                  "result": result, "mail": mail, "needs_agent": needs},
                 ensure_ascii=False))
PY
)
if echo "$PAYLOAD" | grep -q '"needs_agent": true'; then
  wake "muse-brain issue-watch: Issue/メール新規検知" "$PAYLOAD"
else
  silent "issue-watch + mail-watch ok" '{}'
fi
