#!/usr/bin/env bash
# local-search 本体導入（冪等）。秘密は生成のみで出力しない。
set -euo pipefail
STACK="$HOME/workspace/search-stack"
DIST="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$STACK/app" "$STACK/searxng" "$STACK/systemd" "$STACK/state"
cp "$DIST/wrapper.py" "$STACK/app/"
cp "$DIST/searxng/settings.yml" "$STACK/searxng/"
cp "$DIST/systemd/"*.service "$STACK/systemd/"
# SearXNG secret は agent ごとに生成（repoに入れない）
if [ ! -f "$STACK/state/searxng.env" ]; then
  umask 077
  printf 'SEARXNG_SECRET=%s\n' "$(python3 -c 'import secrets;print(secrets.token_hex(32))')" \
    > "$STACK/state/searxng.env"
fi
# venv + SearXNG src（配布不可: 187MB/32MBのため取得手順のみ）
[ -d "$STACK/venv" ] || python3 -m venv "$STACK/venv"
if [ ! -d "$STACK/searxng-src" ]; then
  git clone --depth 1 https://github.com/searxng/searxng "$STACK/searxng-src"
fi
"$STACK/venv/bin/pip" install -q -r "$STACK/searxng-src/requirements.txt" trafilatura
# systemd unit（要root。VMではsudo可否を各自確認）
for u in search-searxng search-wrapper; do
  sudo cp "$STACK/systemd/$u.service" /etc/systemd/system/ 2>/dev/null || \
    echo "warn: $u.service を /etc/systemd/system/ へ手動コピーしてください"
done
sudo systemctl daemon-reload 2>/dev/null || true
sudo systemctl enable --now search-searxng search-wrapper 2>/dev/null || \
  echo "warn: systemctl 有効化は手動で（権限確認）"
echo "done: local_search.py health で検証"
