---
description: context-mode（長文・ログ索引）を導入・更新するときに読む
---
# context-mode

## 何か
長文・ログを文脈に入れず、ローカル索引（SQLite FTS5）で検索ヒットだけ受ける。
skill は skills/context-mode-logs が正本。ここは実体の導入のみ。

## 導入（冪等）
`npm install --prefix ~/workspace/tools/context-mode context-mode@2.2.21`
（Elastic-2.0、版pin。Node >= 24.15 前提。更新は版を上げて同じコマンド）

## 検証
`ctx.py stats` が返る。50KB超のログを索引化して検索ヒットが返ること。

## 既知問題
- 索引は ~/.context-mode に残る。私的文書を入れたら purge する。
- opencode / codex への hook 連携（context-mode setup）はしない（本人決定 2026-12-18）。
- 対象パスはホーム配下（/tmp は拒否される実測あり）。
