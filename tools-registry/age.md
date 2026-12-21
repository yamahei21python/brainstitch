---
description: age暗号化ツールの導入・検証手順。鍵配布や暗号化バックアップで使うときに読む。
---
# age

- 版: v1.2.1 pin（2026-12-20 example-agent実測）。実体は bin/age-linux/age と age-keygen。age-darwinはMac用配置先（現状空）。
- 導入: 公式releaseバイナリを bin/age-linux/ へ配置し実行権限を付ける。
- 検証: `~/workspace/bin/age-linux/age --version` が v1.2.1。
- 注意: 秘密鍵はrepo・チャットに入れない。公開鍵のみ共有可。
