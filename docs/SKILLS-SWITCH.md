---
description: custom-skillsをmuse-brain正本へ切替える手順とリスクを確認するときに読む
---
# skills切替準備（2026-12-20 実測）

> 記録文書（2026-12-20 実測時点の instance 記録）。現行ルールの根拠として引用しない。分類は docs/INDEX.md 参照。

## 差分一覧
- repo skills/ 25本（2026-12-22 実測。ローカル custom-skills との差分は切替時に再実測する）
- repoのみ: agent_liaison_email、local_transit_in_trip（他agent由来、切替で増える）
- last30days の正本は skills/last30days/（旧 tools-dist/last30days/ 複製は公開ツリーに無い。docs/skills-canonical.md 参照）
- 内容差分: amazon_research・load_trim_checklist・yodobashi_purchase は skill.yaml
  （repo側で最小生成したもの。ローカルに無い/古い）、context-mode-logs SKILL.md
  （repo側が3版統合後の正本）、muse-xkit はローカルに .git あり（repoは内容のみ）
- それ以外は hash 一致

## 切替手順（案）
1. ローカル custom-skills を丸ごとバックアップ（canary-backup/）
2. repo skills/ を正本とし、~/workspace/custom-skills を symlink 化できるか実測
   （コアファイルと違い workspace 配下は削除・rename 可能と見込むが未実証）
3. symlink不可なら content-sync（差分検知→agentが書込）。managed skill の
   夜間書込は ingest 退避→PR提案に回す
4. 切替後、skill一覧が repo skills/ の本数どおり表示されるか、managed skill の書込先を確認

## リスク
- managed: true の skill（8本＋agent_liaison_email）は skill-improvement job が
  書き換える。symlink先が repo だと job 書込が未commit差分になり、daemon の
  分類（sync/review）と競合しうる。reject/ingest の実証が切替の前提
- job が atomic rename で書くと symlink が実ファイル化する（INDEXで実証済み）。
  heal見張りの対象追加が必要
- muse-xkit ローカル .git の履歴は切替で失われる（内容は repo と一致確認済み）
