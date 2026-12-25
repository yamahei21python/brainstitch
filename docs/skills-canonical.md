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
   検査単体は不一致を報告するだけだが、validate が
   `config/brain.yaml` のある instance でだけ不一致を error にする
   （下記6）。
4. **managed 表明の表記は `skill_improvement.managed` に統一**する
   （2026-12-26 読取箇所確認: 公開 `tools/check_skill_duplicates.py`、
   instance `tools/import_phase1.py` の2箇所のみで、どちらも
   トップレベル `managed` と `skill_improvement.managed` を同義に読む。
   他に読むコード無し）。トップレベル `managed: false` だった3本
   （amazon_research / load_trim_checklist / yodobashi_purchase）は
   `skill_improvement.managed: false` へ寄せた（意味は不変）。
5. **LOCAL_NOTES 優先は全 skill 共通ルール**（2026-12-26）:
   `skills/<skill>/LOCAL_NOTES.md` がある場合、そのローカルルールは
   上流既定・`skill.yaml` の説明・`SKILL.md` より優先する。
   ローカル差分は `SKILL.md` 本文を書き換えず `LOCAL_NOTES.md` に書く
   （上流更新を取り込みやすくするため）。明記例:
   `skills/last30days/`、`skills/muse-xkit/`。

6. **managed 不一致は instance の validate/CI で error**（2026-12-26）:
   `tools/validate.py` が `config/brain.yaml` のある repo でだけ
   `check_skill_duplicates.managed_report` の不一致
   （未登録・余分）を error にする。CI（validate-pr）の validate
   ステップでそのまま効く。公開repoは brain.yaml が無いため対象外
   （認可リストを持たない）。`status: retired` の skill は認可対象外で、
   `managed_skills` に残っていれば余分として error になる。
   `skills/*/LICENSE` 同士のバイト同一はライセンス文複製として許容する。

## 判断待ち（止めたもの）

- なし（skill.yaml 側だけ managed=true の追加可否は instance 側で
  判断し、2026-12-26 に未登録分を追加して strict 化した）。
