---
description: Grok Build CLI の状態（未ログイン）を確認するときに読む
---
# grok-build-cli

## 状態
導入済み（1.0.70、`~/.grok/bin/grok`）、**未ログイン**。
本人に Grok/xAI アカウントが無く、専用Xアカウントも作らない決定のため、
device-auth は未完了。X検索テストは未実施。
**使えると claim しないこと。** 条件は login 完了＋x_search 実測1件。

## 導入（済）
公式インストーラ https://x.ai/cli/install.sh（実行前に中身を全読みした。
書き込み先は ~/.grok/bin、completions、config.toml、~/.bashrc のPATHブロック。
GROK_DEPLOYMENT_KEY 無しでは外部送信なし）。
