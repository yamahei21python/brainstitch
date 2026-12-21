---
description: Antigravity成果物の受け取り手順を確認するときに読む
---
# agy-deliver

## 何か
Antigravity への引継ぎ・成果物回収の規約とスクリプト。
brief 末尾に PROTOCOL_BLOCK.md を逐語で貼り、成果物は outbox/ の
MANIFEST.json＋DELIVERY で受け取り、agy_get.py が sha256 検証して回収する。

## 導入（冪等）
`~/workspace/agy-deliver/` にスクリプト一式（agy_get.py、PROTOCOL_BLOCK.md 等）を配置。

## 検証
`agy_get.py --help` が返る。テスト outbox で sha256 不一致を弾くこと。
