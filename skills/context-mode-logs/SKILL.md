# context-mode-logs — 長文・ログを文脈に入れずに調べる

context-mode 2.2.21（Elastic-2.0、~/workspace/tools/context-mode に固定導入）を
Muse から使うための薄いラッパー。大きなログ・長文ファイルを丸ごと読まず、
ローカル索引（SQLite FTS5）に入れて検索ヒットだけを受け取る。
実測（2026-12-18）: 306,472B のログを索引化し、検索返答は 2,463B（0.8%）で
埋め込んだ ERROR 行3件を回収できた。

## 使い方

```bash
# 大きいファイル/ログを索引化して検索（返るのはヒット周辺だけ）
python3 ~/workspace/custom-skills/context-mode-logs/scripts/ctx.py search-file <path> "<query>" ["<query2>" ...]

# 出力の大きいコマンドはサンドボックスで回し要約だけ受ける
python3 ~/workspace/custom-skills/context-mode-logs/scripts/ctx.py exec-shell "<shell code>" "<intent>"

# 索引の状態 / 削除
python3 ~/workspace/custom-skills/context-mode-logs/scripts/ctx.py stats
python3 ~/workspace/custom-skills/context-mode-logs/scripts/ctx.py purge muse-<basename>
```

## ルール

- 目安: 50KB 超のログ・出力、または全文が要らない長文はまずこれで当たる。
  数値・固有名詞の検収は、ヒット箇所を原文で開いて裏取りする（索引返答を正としない）。
- 索引データは ~/.context-mode に残る。私的文書を入れたら purge する。
- opencode / codex への hook 連携（context-mode setup）はしない
  （2026-12-18 本人が不要と決定）。
- 更新: `npm install --prefix ~/workspace/tools/context-mode context-mode@<version>`
  で版を固定して入れ直し、上記 search-file で再テストする。
- Node >= 24.15 が前提（example-agent-b/example-agent-c版より吸収）。Muse本体へのhook連携は無く、
  このスキルの薄いMCPクライアント経由で呼ぶ。`ctx.py` 内の `--agent opencode` は
  サーバー起動時の識別子であり、opencodeへの連携・設定変更は行わない。
- `search-file` の対象パスはホーム配下でなければならない（2026-12-18 example-agent-c実測:
  `/tmp` 配下は "outside the project" で拒否された）。source-label は `muse-<ファイル名>`。
- 導入: `npm install --prefix ~/workspace/tools/context-mode context-mode@2.2.21`
