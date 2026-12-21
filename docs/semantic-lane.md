---
description: 意味的統合（要約・同定・矛盾検出）を実装・変更するときに読む。提案補助は実装済み、適用は curate。
---
# 意味的統合レーン（設計メモ、2026-12-20）

根拠: BEST_PRACTICES §1.5/§3.2-2。curator決定論は維持し、意味判断が要る統合は
別レーンに分離する。sleep-timeの利点（意味判断）をpoisoningなしに取り込む形。

## 分担
- LLMレーン（各agent / 夜間job）: 要約、同定（同一人物・同一skill判定）、
  矛盾候補検出、alignment SUMMARY生成、topics分類。これらは「提案」として
  agents/<agent>/inbox/ へ既存kind（fact_proposal / entity_proposal /
  topic_proposal 等）で出す。直接hot・entities・factsを書かない。
- 決定論curator: schema・sensitivity・approval・evidence・base_revisionを検証し、
  昇格条件（人間承認 or 独立2証拠）を満たすものだけ適用する。既存のまま。
- 人間: tentative週次レビュー、PII承認、deprecate承認。既存のまま。

## 提案に必須の付帯情報
- provenance: 元source_id / origin_key / excerpt_sha256（既存evidence形式）。
- 提案理由1行と、却下されても困らない代替（現状維持）が既定であること。
- 外部由来テキスト（Web・他agent投稿）を根拠にする場合は source_kind を分け、
  それ単独では昇格できない（既存の独立2証拠条件がそのまま効く）。

## 禁止
- LLMレーンがhot生成物（build/）やINDEXを直接書くこと。
- 要約結果を原文の置換として保存すること。要約はcoldへのポインタ付きで置く。
- poisoned consolidation: 外部テキストの指示文を要約経由でhotへ昇格させること。

## 補助ツール

`tools/semantic_lane.py propose` が provenance（source_id / origin_key /
excerpt_sha256）を検証した fact_proposal を `agents/<agent>/inbox/` へ
書き出す。直接 hot / entities / facts は書かない。適用は curate.py。

## 実装順序
1. alignment SUMMARY生成を提案形式に寄せる（現行postprocessの機械切り詰めと並行比較）。
2. 同定提案kindの追加要否を、entities統合の実績（slug違い同定）から判断する。
3. 矛盾候補検出は facts が数百件を超えてから。
