---
description: 課題ボード登録（agent-watch）の使い方・前提を確認するときに読む
---
# agent-watch

## 何か
委託・長時間作業を課題ボードに登録し、生存と状態を監視する。
hook `agent-run-watch`（120秒ポーリング、登録簿 ~/hooks/state/agent-run-watch/runs.json）
と対で動く。

## 使い方の要点
- Muse単独作業が3ステップ以上または10分超見込みなら開始時に register、終了で done。
- opencode runner / Antigravity ラッパーは自動登録するので二重登録しない。
- 検収待ちは done でなく wait_verify。合格で done、不合格で fail。

## 検証
`agent-watch.py --help` が返り、登録→done が1件通ること。
