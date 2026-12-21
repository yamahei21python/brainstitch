---
description: opencode委託runnerの前提・復旧を確認するときに読む
---
# opencode-runner

## 何か
委託の入口 `~/workspace/opencode-runner/run.py --agent <name>`。
Gemini Lite / Zro レーン振り分け。Zen は緊急時のみ。
全体図は opencode-delegation の ROUTING_RULES が正本。

## 前提
- Mac側 opencode サーバーが Tailscale 経由で到達可能であること。
  Macスリープで切断する。作業中は caffeinate。
- provider の鍵は Vault / 接続経由。repo・registry に実値を書かない。

## 検証
runner の health が返ること。落ちていたら委託せず Muse 直接でやる
（ラッパーエラー時は聞かずに自分でやる、が恒常ルール）。

## 既知問題
- `--continue` は同じ cwd の前セッション再開。再試行は fresh でなく continue。
- opencode.jsonc の残骸は、ラッパー生成かつ所有プロセス不在のときだけ自動削除。
