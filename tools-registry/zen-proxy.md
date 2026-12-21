---
description: zen-proxy（Zen無料枠中継）の構成。Zenレーンを使うときに読む。
---
# zen-proxy

- 実体: bin/zen_proxy_relay.py（CONNECT中継、ZenリクエストをMac出口へ）＋ bin/zen_free_check.py（枠確認）。
- 位置づけ: Zenは緊急時のみ。通常はopencode runnerのGemini/Zroレーンを使う。
- agent-local。検証: ファイル存在確認。
