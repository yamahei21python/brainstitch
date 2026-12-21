---
description: last30days（X抜き）の導入・検証手順。直近30日調査ツールを入れる・直すときに読む。
---
# last30days

- 版: v5.1.0 pin。X抜き固定のラッパー ~/workspace/bin/last30days 経由で使う。
- 禁止: cookie読取、RustバイナリDL、X利用（方針: X検索はApify経由のみ）。
- 動作確認済み: HN・GitHub・YouTube。RedditはVM出口IPから403で読めない（SearXNG site:reddit.comで代替）。
- 詳細: custom-skills/last30days の LOCAL_NOTES
- 2026-12-20 example-agentで導入・検証済み。
