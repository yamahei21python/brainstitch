---
description: tools-registry の版 pin 状況と未 pin の理由、verify 結果の集約案を確認するときに読む
---
# 版 pin 状況（2026-12-21 実測）

全 24 件中、pin 済み 14 件 / 未 pin 10 件。

## 今回 pin したもの（repo-bundled）

実体がこの repo 内に同梱され、版番号を持たないものは
`version: "repo-bundled"` とした。pin の実体はこの repo の commit であり、
配布物の版は repo の版と一致する。`tools/verify_tools.py` は
`version_cmd` が無い限り不一致判定をしないため、誤検知は起きない
（実測: 4 件とも `present` 判定）。

- muse-xkit（`skills/muse-xkit/` 同梱）
- agy-deliver（`tools-dist/agy-deliver/` 同梱）
- agent-watch（`tools-dist/agent-watch/` 同梱）
- delegate-launch（`tools-dist/delegate-launch/` 同梱）

## 未 pin のまま残すものと理由（10 件）

| name | 理由 | pin できる条件 |
|---|---|---|
| local-search | 上流 SearXNG の取得 commit・trafilatura の版が未記録 | install 手順で取得元 commit / 版を固定し記録する |
| uv | agent 間で版差あり（0.13.6 / 0.13.5、registry notes 記載） | 全 agent の版を揃えるか、許容範囲 pin の仕組みを入れる |
| ai-activity-calendar | 外部 repo の clone。追従運用で commit pin 未決定 | pin 運用（固定 commit か追従か）を決める |
| opencode-runner | agent-local。実体は各環境側で版番号なし | 共通化時に repo 同梱化するか版を付ける |
| ssh-mba | agent-local のラッパー群。版番号なし | 同上 |
| zen-proxy | agent-local。版番号なし | 同上 |
| resident-hooks | agent ごとに中身が違う集合。単一の版が存在しない | 対象外（集合は pin しない） |
| agent-local-tools | agent 固有ツールの集合。単一の版が存在しない | 対象外（集合は pin しない） |
| bcalendar | candidate。実体未取り込み | 採用決定後に実体と版を記録 |
| discarded-tools | not-adopted（導入しない） | 対象外 |

## verify 結果を status に集約する案（未実装）

現状 `registry.yaml` の `status` は採用判断（adopted / candidate /
not-adopted 等）であり、導入状態は書かない設計（README 参照）。
verify 結果（present / absent / version-ok / version-mismatch 等）は
各 VM の実測であり、repo に書くと即座に嘘になる。

集約するなら、repo ではなく各 agent のローカル状態ファイル
（例: `~/workspace/tools-registry-status.json`）へ
`verify_tools.py --json`（要実装）の出力を時刻付きで書き、
heartbeat / status 表示がそれを読む形を提案する。
repo 側に集約する場合は「宣言（registry）」と「実測スナップショット
（agent 別・時刻付き・自動生成）」を別ファイルに分け、
手編集禁止と明記すること。実装は別 Issue で判断する。
