---
description: 追加共通化候補5件の価値・リスク・工数・推奨順位を判断するときに読む
---
# 追加共通化の調査（2026-12-20 実測）

> 記録文書（2026-12-20 実測時点の instance 記録）。現行ルールの根拠として引用しない。分類は docs/INDEX.md 参照。

## 推奨順位

| 順位 | 候補 | 価値 | リスク | 工数 |
|---|---|---|---|---|
| 1 | hook定義配布物化 | 高（再現性・復旧） | 低 | 小 |
| 2 | connectors helper配布 | 高（実体の統一） | 中（秘密混入） | 中 |
| 3 | alignment SUMMARY | 中（hot圧縮） | 中（job競合） | 小 |
| 4 | config/skills.yaml共通版 | 低 | 中（runtime所有） | 小 |
| 5 | SOUL/IDENTITY | 低（現状同一） | 低 | 小（本人判断待ち） |

## 1. hook定義配布物化（推奨1）

現状: heal/curator/snapshot の3hookは各自が手登録。heal-watchスクリプト案は
tools-dist/heal-watch/ にあるが、curator/snapshot の定義は repo に無い。
example-agent実測: ~/hooks/scripts/ に3本、poll 300/900/3600秒、venv python必須、
slug env必須（未設定で実際に失敗した）。
価値: VM再構築・新agent追加時に一発で再現できる。失敗知見（venv・slug・
identity）が定義に焼き込まれる。
リスク: 低。配布は定義ファイル＋登録手順のみ、秘密なし。
工数: 小。tools-dist/hooks/ に3定義＋install手順、半日未満。

## 2. connectors helper配布（推奨2）

現状: 文書（CONNECTOR.md 34件）は共通化済み。実体は各自ローカル:
example-agent実測 custom-connectors 32件・173ファイル・968KB、うちスクリプト40本。
example-agent-b/example-agent-cは文書だけ受け取り、helperが無い connector は使えない
（local-search で実際に発生し、tools-dist配布で解消した）。
価値: 高。文書と実体の乖離が消え、3人で同じ道具が使える。
リスク: 中。helperに鍵・tokenが埋まっていないか全件スキャン必須。
connector.yaml は接続状態を含むため配布対象外（文書＋helperのみ）。
工数: 中。32件の棚卸し＋スキャン＋tools-dist化、1日程度。

## 3. alignment SUMMARY（推奨3）

現状: SYNTHESIS は各自別内容（Mac 20.3KB / X 16.5KB / OPPO 13.6KB）。
SUMMARY.source.md は example-agent のみ（1,765B）。固定パス
~/dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md は夜間job生成物で、
上書きすると job の入力・出力が壊れる恐れがあり未切替。
価値: 中。hot圧縮（20KB→1.8KB）だが、alignment は現在も常駐注入されており、
SUMMARY化は注入経路の変更が前提。
リスク: 中。job競合と、関係性の細部喪失。
工数: 小〜中。各自SUMMARY作成＋注入可否の実証が先。

## 4. config/skills.yaml共通版（推奨4）

現状: Mac 12,197B / X 12,237B / OPPO 12,197B。差分は接続状態
（connected/available）と setup_handle のみで、優先設定の差はほぼ無い。
runtimeが読み書きするファイルで、共通版を書いても runtime に上書きされる。
価値: 低。現状すでにほぼ同一。
リスク: 中。runtime所有ファイルへの介入は競合源。
工数: 小だが、やらない判断が妥当。差分監視だけ modes に残す。

## 5. SOUL/IDENTITY（推奨5）

現状: SOUL.md は3人完全一致（md5同一、795Bテンプレ）。
IDENTITY.md は各自微差（253B前後、ほぼテンプレ）。
価値: 低。共通化しても現状と変わらない。
リスク: 低。
工数: 小。人格・名前を本人が決めたら、その時点で共通版を1つ置く。
それまでは現状維持で問題なし。
