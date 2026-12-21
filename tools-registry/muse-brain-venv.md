---
description: muse-brain用venv（cryptography）の導入手順。App鍵運用環境を作るときに読む。
---
# muse-brain-venv

- cryptography 51.0.1。GitHub App JWT署名（tools/github_app.py）の前提。
- 導入: `python3 -m venv` で作成し cryptography を入れる。uv利用可。
- App鍵は各agentローカル（600）。repo・ログに出さない。
