---
description: docs/ の各文書が現行ルールか過去の記録かを確認するときに読む
---
# docs 索引（現行 / 記録の分離）

既存文書は移動・削除せず、ここで分類する（2026-12-21 時点）。
「現行」は今も従うルール・手順、「記録」は当時の判断・実測の保存であり、
現行ルールの根拠として引用しない。

## 現行（従う文書）

| 文書 | 内容 |
|---|---|
| [operations.md](operations.md) | 常駐運用・登録手順 |
| [gate.md](gate.md) | App 側マージゲート（保護パス・承認条件） |
| [sync-operations.md](sync-operations.md) | desired 配布・Workers 管理・client 定期実行・監視 |
| [approvals.md](approvals.md) | 人間承認ファイルの運用 |
| [email-triage.md](email-triage.md) | email 方針（確定済み） |
| [hosts.md](hosts.md) | host 棚卸し（`config/hosts.yaml` の解説） |
| [timestamps.md](timestamps.md) | 時刻・hash 規則 |
| [SKILLS-SWITCH.md](SKILLS-SWITCH.md) | skills 正本切替の手順。切替完了後は「記録」へ移す |
| [COMMONIZE-NEXT.md](COMMONIZE-NEXT.md) | 追加共通化候補の判断材料。決定後は「記録」へ移す |
| [semantic-lane.md](semantic-lane.md) | 意味的統合レーンの設計メモ（提案補助は `tools/semantic_lane.py`） |
| [skills-metadata.md](skills-metadata.md) | skill.yaml 正規化計画（Phase 1） |

## 記録（当時の判断・実測。現行ルールではない）

| 文書 | 内容 |
|---|---|
| `docs/COMPOSITION.md`（非公開） | 構成比較と最適構成案（2026-12-20、instance 固有の実測値を含むため未同梱） |
| `docs/INTEGRATION-2026-12-20.md`（非公開） | 統合で取り込んだもの・捨てたものの記録（実名を含むため公開ツリーには未同梱） |
| `docs/IMPORT-CLEANUP-2026-12-20.md`（非公開） | import/ 整理で削除したファイルと移動先の記録（instance パスを含むため未同梱） |

## 実施記録ルールの置き場

活動記録の原則と手順は次の分担で置く。使う記録先サービス・
認証情報の置き場・再発行手順などの instance 固有値は
instance 側文書で定義し、公開文書には書かない。

- `AGENTS.md`: 「完了報告の前に 1 成果 1 件記録する」という原則
- `rules/peer-agents.md`: 記録手順の詳細（正本）
- `docs/operations.md`: 未記録チェックの運用
- `tools-registry/` の該当手順書: 導入手順（instance が使う場合）
