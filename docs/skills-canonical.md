---
description: skillsとtools-distの正本、managed定義の正を判断するときに読む
---
# skills 正本一本化（#53、2026-12-21 実測）

検査: `python tools/check_skill_duplicates.py --repo .`
（`--json` / `--strict-managed` / `--write-generated` あり）

## 実測

- `skills/` は23本、全本に `SKILL.md` と `skill.yaml` がある。
- `tools-dist/` で skill 形（直下に `SKILL.md`）なのは
  `last30days` の1本のみ。`skills/last30days` は存在しない。
  つまり現時点で二重実体は無く、唯一の実体は
  `tools-dist/last30days/` である。
- `skills/`＋`tools-dist/` の非空ファイルでバイト同一の複製は1組のみ:
  `tools-dist/local-search/local_search.py` と
  `tools-dist/connectors/custom.local-search/bin/local_search.py`。
  （空ファイル同士の一致は複製として数えない。managed 8本の
  `.write-lock` 空ファイルはこれに当たる。）
- managed 表明は二重定義になっている:
  - `config/brain.yaml` の `managed_skills`: 8本
  - 各 `skill.yaml` の managed=true（`skill_improvement.managed`
    形式10本。別にトップレベル `managed: false` が3本）
  - 差分は `agent_liaison_email` と `local_transit_in_trip` の2本が
    skill.yaml 側だけ true。brain 側だけのものは0本。

## 決めたこと（機械的に寄せた分）

1. **skill 文書の正本は `skills/`**。ただし `last30days` は例外として
   当面 `tools-dist/last30days/` が唯一の正本実体であり、
   `skills/` へ複製しない（複製すると秘密スキャン allowlist が
   二重化する。docs/SKILLS-SWITCH.md 参照）。
2. **バイト同一複製は宣言済み1組だけ許容**する。正本は
   `tools-dist/local-search/local_search.py`、生成物は
   `tools-dist/connectors/custom.local-search/bin/local_search.py`。
   生成物は手編集せず、`check_skill_duplicates.py
   --write-generated` で正本から再生成する。未宣言の新規複製と
   宣言済みペアの乖離は検査で error になる。
3. **managed の認可正本は `config/brain.yaml` の明示リスト**とする。
   理由: job の書込認可は保護パス側の明示リストで fail-closed に
   すべきで、skill 自身の自己申告（skill.yaml）で認可を広げない。
   skill.yaml 側の `skill_improvement` は由来・測定の記録として残す。
   検査は不一致を報告するが、既定では error にしない。

## 判断待ち（止めたもの）

- `agent_liaison_email` / `local_transit_in_trip` を
  `managed_skills` に追加するか。どちらも他 skill への amendment で
  あり、managed 8本とは性格が違う可能性があるため、勝手に追加しない。
  追加する場合は brain.yaml へ2本足すだけで検査の不一致は消える。
- `last30days` を `tools-dist/` から `skills/` へ移すか。移動は
  配布経路（tools-registry の install 手順）と秘密スキャン
  allowlist の移行を伴うため、切替判断とセットで決める。
- トップレベル `managed: false`（3本）と
  `skill_improvement.managed` の表記統一。意味は同じ「非 managed」
  と読めるが、外部 job がどちらのキーを読むか未確認のため
  機械的に書き換えない。確認できたら false 側を寄せる。
- 削除が必要なものは現時点で無し（破壊的削除はしていない）。
  将来 `last30days` を移す場合、旧 `tools-dist/last30days/` の
  削除が候補になる。
