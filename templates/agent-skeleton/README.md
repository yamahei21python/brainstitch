---
description: 新規agentの骨格を作るときに読む
---
# agent骨格テンプレート（#52）

既存3agentの骨格を実測して決めた共通形。新規agent追加時はこの
ディレクトリを `agents/<agent>/` へ複写し、`{{agent}}` 等の
プレースホルダを置換してから使う。実データ（人物・記憶・接続状態）は
含めない。不足チェックは読み取り専用スクリプトで行う。

```sh
python tools/check_skeleton.py --repo .
python tools/check_skeleton.py --repo . --json
```

## 共通形（必須）

- 直下: `AGENTS.overlay.md` / `IDENTITY.md` / `SOUL.md` / `TOOLS.md` / `USER.md`
- `alignment/SUMMARY.source.md` / `alignment/SYNTHESIS.md`
- `config/skills.yaml`（runtime生成物の置き場。接続状態を捏造しない）
- `memory/people/INDEX.full.md` / `INDEX.hot.md`
- `memory/groups/INDEX.full.md` / `INDEX.hot.md`
- `memory/sources/index.md` / `recent.md`
- ディレクトリ: `memory/archive/` / `memory/topics/` / `inbox/`
  （空ディレクトリは `.gitkeep` で保持する）

## 実測メモ（2026-12-21）

必須17項目（ファイル14＋ディレクトリ3）に対して不足は合計11件。
内訳は `tools/check_skeleton.py` の出力が正。不足の補完は各agentの
判断で行い、チェックスクリプトは修正しない。
