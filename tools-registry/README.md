---
description: ツール導入レジストリの設計と使い方を確認するときに読む
---
# tools-registry

ツールの「導入方法」を共通化するための宣言的manifest。
文書（skill/connector）だけ共通化しても実体は各VMローカルに残るため、
導入・検証の手順そのものを正本化する。

## 設計
- `registry.yaml`: 宣言。name / purpose / scope / version pin / install_cmd /
  verify_cmd / health_cmd / secrets要否 / 依存。**導入状態は書かない**
  （状態は各VMの実測で、書くと即座に嘘になる）。
- `<name>.md`: 導入手順・注意・既知問題。description frontmatter（いつ読むか）必須。
- `tools/verify_tools.py`: registryを読んで presence→version→health を判定し表で出す。
  決定論・副作用なし。installは実行しない。healthは `--health` 指定時のみ。
- installは冪等であること。自動実行はせず、人間/agentが手順を読んで実行する
  （勝手にインストールしない、が安全側の既定）。
- secretsは要否と参照先のみ。実値は書かない。
- 未採用ツールも status: not-adopted で残す（再調査の重複を防ぐ）。

## 使い方
```bash
python3 tools/verify_tools.py --repo .          # 存在と版だけ
python3 tools/verify_tools.py --repo . --health # health_cmd も実行
```

## TOOLS.md との関係
各agentの TOOLS.md は「レジストリ参照＋agent固有メモ」だけを持つ。
共通の導入手順を TOOLS.md に複製しない。
