---
description: muse-brainのhook6本を新agent・VM再構築時に登録するときに読む
---
# muse-brain hooks 配布物

heal / curator / snapshot / night-sync / issue-watch / heartbeat の6hook定義。
スクリプトは全 agent バイト同一で配布し、agent固有値（agent名・clone
パス・venv・App ID等）は直書きせず環境変数 > agent.env
（既定 `~/.config/muse-brain/agent.env`）から読む（#49。必須キーが
無ければ誤agent実行を避けて wake する）。登録は Muse の hooks 機能で
行い、スクリプト本文をそのまま渡す。登録前に dry_run で silent を
確認してから enable する。導入手順の全体は `docs/adoption-guide.md`。

## 前提

- muse-brain clone（パスは agent.env の `MUSE_BRAIN_REPO`。スクリプトは
  手修正しない）
- venv（cryptography + pyyaml、パスは agent.env の `MUSE_BRAIN_PY`）。
  system python では curator/heal が落ちる（2026-12-20 実失敗）
- agent.env（600、repo 外）: `tools/agent.env.example` 参照。必須は
  `MUSE_BRAIN_AGENT` / `MUSE_BRAIN_REPO` / `MUSE_BRAIN_PY` /
  `MUSE_BRAIN_APP_ID` / `MUSE_BRAIN_INSTALLATION_ID`
  （App ID は `config/hosts.yaml` の自 agent 行）
- 自 agent の GitHub App 鍵 `~/.config/muse-brain/app-<agent>.pem`（600）

## 登録パラメータ

正本は `config/hooks.yaml`（poll・slot時刻帯・wakeプロンプト本文・
報告条件まで含む）。下表と `registration.template.json` は生成物なので
手で直さず、正本を直して
`<venv>/bin/python tools/hooks_config.py --repo . --write` で再生成する
（heartbeat の poll表も同時に生成される。乖離は validate が error に
する）。登録時は `<venv>/bin/python tools/hooks_config.py --repo .
--emit-registration --agent <agent名>` の JSON を使い、register=true の
hook だけを poll・wake_prompt そのままで登録する。

<!-- BEGIN GENERATED: hooks登録表 (config/hooks.yaml / tools/hooks_config.py) -->
| id | 実行 | poll | slot（実行時刻帯） | script | wake時プロンプト要旨 |
|---|---|---|---|---|---|
| muse-brain-heal | local | 300秒 | poll間隔 | muse-brain-heal.sh | heal.log末尾とsymlink状態、auto-pull/script-sync/drift-checkの乖離payloadを確認し原因・対処を報告 |
| muse-brain-curator | central（登録しない） | 900秒 | 中央cron 17 */6 * * * UTC | muse-brain-curator.sh | curator.log末尾を確認し原因・対処を報告。鍵・tokenを出さない |
| muse-brain-phase05-snapshot | local | 3600秒 | poll間隔 | muse-brain-phase05-snapshot.sh | snapshot失敗の原因を報告 |
| muse-brain-night-sync | local | 3600秒 | 毎日03:00-06:00 Asia/Tokyo（失敗時同日再試行最大3回） | muse-brain-night-sync.sh | コアファイル差分をwriteツールで同期し報告 |
| muse-brain-issue-watch | local | 60秒 | poll間隔 | muse-brain-issue-watch.sh | Issue新規コメントとMuse Mail新規受信を検知。wake payload の result.new_comments[].body（依頼本文、上限4000字）と mail.new_messages[]（メールメタデータ）を確認し、各自宛は実施して完了/未完了/理由で本人へ必ず報告。新規スレッドのメール依頼は要約して本人承認後に実施・返信。body_truncated=true のときだけ url で全文確認 |
| muse-brain-heartbeat | local | 900秒 | poll間隔 | muse-brain-heartbeat.sh | 停止hookをhooks.listで確認し再登録・enableして報告 |
<!-- END GENERATED: hooks登録表 -->

curator は中央実行（central）のため登録しない。既存ローカル hook が
あれば停止する（スクリプト配布は移行期・緊急手動用）。App ID /
Installation ID は agent.env から読む（case 表は廃止）。
night-sync は毎日03:00-06:00 JST の固定時刻帯に実行し、失敗時は slot を
消費せず同日再試行する（判定は `tools/night_sync.py`、正本は hooks.yaml
の slot）。初回は基準記録のみで遡らない。
issue-watch は対象 Issue を `MUSE_BRAIN_WATCH_ISSUES`（既定 `10`）で指定し、
既読は `~/hooks/state/muse-brain-issue-watch/` に保持。初回は既読記録のみで
過去コメントでは wake しない。自 bot コメントも除外する。

## 失敗知見（焼き込み済み）

- slug は `MUSE_BRAIN_REPO_SLUG`。`MUSE_BRAIN_REPO`（パス）を流用すると
  push 先 URL が壊れる
- git identity 未設定は sync_daemon が bot identity を自動設定する
- コアファイル（AGENTS/MEMORY等）はシェル書込禁止。heal の content-sync は
  skip-protected になり全体は落ちない。実同期は agent の write ツールで行う
- heal-watch 旧案（tools-dist/heal-watch/）は本配布物に統合。旧案は
  python3 直書きのため使わない

heartbeat は各 hook の最終実行（~/hooks/logs/<id>.jsonl の finished_at_ms）を
記録し、poll×3+600秒を超えて止まっていたら wake する（再通知は6時間に1回）。
heartbeat 自身の停止は検知できないため、他 hook と合わせて登録する。

## 配布スクリプト同期（script-sync）

`muse-brain-script-sync.sh`（本体 `tools/script_sync.py`）は単独 hook では
なく heal（300秒）から呼ばれる。正本 `tools-dist/hooks/` と配置先
`~/hooks/scripts/` を sha256 照合し、差分は旧版を
`~/hooks/state/script-sync/backup/<timestamp>/` へ退避して原子配置する
（自己置換は次回 poll から効く）。あわせて `config/hooks.yaml` と
`registration.template.json` の整合（id・poll・register 既定・script 実在）
を検査する。差分配置・登録乖離・正本異常の時だけ wake し、差分なしは無言。
正本異常（不在・対象0件・空ファイル）時は配置物を触らない。導入時は
初回だけ本スクリプトと更新版 heal を手で配置し、以降は自動追随する。

## 乖離検知（drift-check）

`muse-brain-drift-check.sh`（本体 `tools/drift_check.py`）も単独 hook
ではなく heal（300秒）から呼ばれる。HEAD vs origin/main
（ahead/behind）、作業ツリー dirty 件数、symlink 3点
（`~/memory/people/INDEX.md`・`~/memory/groups/INDEX.md`・
`~/workspace/custom-skills`）、home `MEMORY.md` vs
`build/MEMORY.<agent>.md` を照合し、乖離時のみ wake する
（配布スクリプト hash は script-sync の担当で重複検査しない）。
fetch は認証情報を扱わない素の `git fetch origin main` を既定
3600秒にスロットルし、失敗・ref 不在・agent 不明は unknown として
無音。同一 signature（乖離種別の集合）の再通知は抑止し、6時間
経過で再通知する。状態は `~/hooks/state/drift-check/`。
導入時は初回だけ本スクリプトと更新版 heal を手で配置し、以降は
script-sync が自動追随させる。
