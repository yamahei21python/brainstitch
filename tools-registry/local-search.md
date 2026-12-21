---
description: ローカル検索基盤（SearXNG+Trafilatura）を導入・復旧するときに読む
---
# local-search（custom.local-search）

## 何か
SearXNG（検索、127.0.0.1:8888）＋ Trafilatura（本文抽出）を、小さいHTTP wrapper
（127.0.0.1:8899）で束ねたVMローカル検索基盤。アカウント・APIキー不要。
connector文書は connectors/custom.local-search/ が正本。ここは導入手順のみ。

## 導入（冪等）
1. `tools-dist/local-search/install.sh` を実行（settings.yml・systemd unit 2本・
   wrapper は repo 配布済み。venv 187MB と SearXNG src 32MB は配布不可のため
   install.sh が clone/pip で取得。SEARXNG_SECRET は現地生成し repo に入れない）。
2. wrapper は `app/wrapper.py`。ページ取得は curl を使う（urllib は egress proxy で
   timeout する。Trafilatura 自前fetchも proxy を無視するので使わない）。
3. systemd unit 2本（search-searxng / search-wrapper）の正本コピーは
   `~/workspace/search-stack/systemd/`。`/etc/systemd/system/` へコピーして
   daemon-reload、有効化。Docker/Podman は使わない（VMに無い）。
4. helper `custom.local-search/bin/local_search.py` は HTTP クライアントのみ。

## 検証
`local_search.py health` が ok。検索1件・抽出1件が返ること。

## 既知問題
- tailnet bind 不可（VMのTailscaleはクライアント専用）。localhost のみ。
  Macへ tailnet URL を渡さない。
- heal hook（search_stack_heal.sh、5分ポーリング）は定義済みだが、
  poller登録の実証が未了。VM置換後の自動復旧は「スクリプトはあるが自動とは言えない」。
- SearXNG は開発サーバー（python -m searx.webapp）。単独利用・非公開前提。
- 結果0件はローカルエンジン限界の可能性。Webに無い証明にはならない。
