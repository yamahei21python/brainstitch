---
description: custom-connectorsのhelper実体を各agentへ配置するときに読む
---
# connectors helper 配布物

`connectors/`（CONNECTOR.md 34件、共通正本）に対応する helper 実体。
example-agent の `~/workspace/custom-connectors/` から `bin/*.py` のみ取り込んだ
（31 connector・40本）。2026-12-20 全件秘密スキャン hit 0
（誤検知4件は目視確認のうえ scan_secrets.py allowlist に正確な
メッセージ単位で登録）。

## 配置方法

各 agent は自分の `~/workspace/custom-connectors/<name>/bin/` へ
該当 helper を複写する。文書は repo `connectors/<name>/CONNECTOR.md` が正本。

## 配布対象外（各自ローカル）

- `connector.yaml`: 接続状態・setup_handle を含むため各自のものを使う
- 鍵・token・パスワード類: Vault / Secure Vault 経由のみ。repo に入れない
  （custom.opencode/server-password 等は取り込んでいない）
- `__pycache__`、`.write-lock`、`work/`、`.bak` 類: 生成物・作業ファイル

## 注意

- helper は surrogate / Vault 経由で認証情報を得る前提。鍵が無い agent では
  文書だけあっても使えない connector がある
- custom.estama-r2 は helper 無し（文書のみ）。custom.local-search の
  本体は tools-dist/local-search/ が配布正本
- helper を更新したら本配布物へも反映し、秘密スキャンを再実行する
