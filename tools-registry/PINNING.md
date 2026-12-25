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

## verify 結果を status に集約（実装済み 2026-12-26）

現状 `registry.yaml` の `status` は採用判断（adopted / candidate /
not-adopted 等）であり、導入状態は書かない設計（README 参照）。
verify 結果（present / absent / version-ok / version-mismatch 等）は
各 VM の実測であり、repo に書くと即座に嘘になる。

そのため実測は repo 外のローカル status 成果物に時刻付きで書き、
集めた status を突合する:

```bash
# 各 agent のVMで（秘密は含まれない）
python3 tools/verify_tools.py --repo . --agent <agent> \
  --write-status ~/hooks/state/tools-status.<agent>.json
# 3人分を突合し、版不一致を検出（不一致があれば exit 1）
python3 tools/verify_tools.py --compare \
  tools-status.MacMuse.json tools-status.XMuse.json tools-status.OPPOMuse.json
```

- `--json`: 時刻なし・決定論の JSON（パイプ・テスト用）
- `--write-status PATH`: `schema/agent/generated_at/tools/counts/pin_issues`
  を持つ status JSON（mode 600・atomic）。`tools[]` は
  `{name, scope, status, pin, state, version, detail}`
- `--compare FILE...`: `{agents, tools:[{name, states, versions, mismatch}],
  mismatches}` を出力。observed `version` が agent 間で割れる、または
  `version-mismatch` の行を不一致として検出する
- 実測スナップショットは repo に書かない（手編集禁止）

### pin 方針の機械チェック

`tools/verify_tools.py` が registry を読んで `pin_issues` を報告する
（既定は報告のみ、`--strict-pins` で exit 1。基準日は `--today` で固定可）:

- `scope: common` の `status: adopted` で `version: unpinned` は
  **`unpinned_reason` 必須**（無ければ `unpinned-reason-missing`）
- `scope: undecided` は **`review_by`（YYYY-MM-DD）必須**。
  無ければ `undecided-deadline-missing`、日付不正は
  `undecided-deadline-invalid`、期限切れは `undecided-expired`

`unpinned_reason` / `review_by` は registry に追記済み（期限は仮置き、
本人判断で更新可）。
