---
description: skillsとtools-distの正本、managed定義の正を判断するときに読む
---
# skills 正本一本化（#53）

検査: `python tools/check_skill_duplicates.py --repo .`
（`--json` / `--strict-managed` / `--write-generated` あり）

## 実測（2026-12-22、公開ツリー）

- `skills/` は25本、全本に `SKILL.md` と `skill.yaml` がある。
  `last30days` を含め、skill の実体はすべて `skills/` 配下にある。
- `tools-dist/` に skill 形（直下に `SKILL.md`）の実体は無い
  （検査出力 `tools-dist skill-like: []`）。旧 `tools-dist/last30days/`
  の複製は公開ツリーには無く、正本は `skills/last30days/` のみ。
  instance 側に旧複製が残っている場合の再混入防止として、
  `tools/export_public.py` の除外と `tools/scan_secrets.py` の
  誤検知 allowlist には旧パスへの防御的参照を残している。
- `skills/`＋`tools-dist/` の非空ファイルでバイト同一の複製は
  宣言済み1組のみ: `tools-dist/local-search/local_search.py` と
  `tools-dist/connectors/custom.local-search/bin/local_search.py`。
  （空ファイル同士の一致は複製として数えない。）
- managed 表明は二重定義になっている:
  - instance 側 `config/brain.yaml` の `managed_skills`（明示リスト。
    公開ツリーには実値が無く、検査では brain=0 と出る）
  - 各 `skill.yaml` の managed=true（`skill_improvement.managed`
    形式10本。別にトップレベル `managed: false` が3本）

## 決めたこと

1. **skill 文書の正本は `skills/`**（`last30days` を含む例外なし）。
   `tools-dist/` へ skill 実体を複製しない。
2. **バイト同一複製は宣言済み1組だけ許容**する。正本は
   `tools-dist/local-search/local_search.py`、生成物は
   `tools-dist/connectors/custom.local-search/bin/local_search.py`。
   生成物は手編集せず、`check_skill_duplicates.py
   --write-generated` で正本から再生成する。未宣言の新規複製と
   宣言済みペアの乖離は検査で error になる。
3. **managed の認可正本は instance 側 `config/brain.yaml` の
   明示リスト**とする。理由: job の書込認可は保護パス側の明示
   リストで fail-closed にすべきで、skill 自身の自己申告
   （skill.yaml）で認可を広げない。skill.yaml 側の
   `skill_improvement` は由来・測定の記録として残す。
   検査は不一致を報告するが、既定では error にしない。

## 判断待ち（止めたもの）

- skill.yaml 側だけ managed=true の skill を instance 側
  `managed_skills` に追加するかは instance 側の判断とし、
  公開ツリーでは決めない。
- トップレベル `managed: false`（3本）と
  `skill_improvement.managed` の表記統一。意味は同じ「非 managed」
  と読めるが、外部 job がどちらのキーを読むか未確認のため
  機械的に書き換えない。確認できたら false 側を寄せる。
