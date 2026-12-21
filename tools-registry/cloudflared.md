---
description: cloudflared（Cloudflare Tunnel）の導入・検証手順。トンネルを使うときに読む。
---
# cloudflared

- 版: 2026.12.0（2026-12-20 example-agent実測）。実体は bin/cloudflared。
- 導入: 公式バイナリを bin/ へ配置。
- 検証: `~/workspace/bin/cloudflared --version`。
- 注意: トンネル認証情報はローカルのみ。repoに入れない。agent-local。
