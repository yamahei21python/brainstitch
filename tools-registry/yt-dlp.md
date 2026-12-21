---
description: yt-dlpの導入・検証手順。動画/字幕取得ツールを入れる・直すときに読む。
---
# yt-dlp

- 版: 2026.12.12 pin。実体は tools-venv、~/workspace/bin/yt-dlp から呼ぶ。
- 導入時の注意: certifi を除去する（VM出口TLS MITMで検証失敗するため）。node JSランタイムを設定する。
- 検証: `~/workspace/bin/yt-dlp --version`、日本語自動字幕と形式一覧が取れること。
- 2026-12-20 example-agentで導入・検証済み。
