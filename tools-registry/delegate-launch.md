---
description: delegate_launch.py（委託起動確認）の導入・使い方。長時間委託を起動するときに読む。
---
# delegate-launch

- 実体: bin/delegate_launch.py（単一Pythonスクリプト、依存なし）。
- 使い方: `delegate_launch.py --log <log> --grace 25 -- <cmd...>`。判定は alive / alive_with_errors / completed / dead のJSON。
- ルール: 長い委託・バックグラウンド実行は必ずこれ経由で起動し、alive判定を得てから「実行中」と報告する。
- 検証: `python3 ~/workspace/bin/delegate_launch.py --help`。
