---
description: 常駐hook群の位置づけ。監視・heal系hookを棚卸しするときに読む。
---
# resident-hooks

- 実体: hooks/scripts/ 配下の常駐hook群（agent-run-watch、agy-orphan-watch、ene-keepalive、estama系、bbs系等）。
- 方針: 共通化しない。各agentの役割・担当プロジェクト依存のため、レジストリには存在だけを記録する。
- muse-brain関連hook（curator、phase05 snapshot）は各agentが自分のVMに登録する。
