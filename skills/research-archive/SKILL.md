---
name: research-archive
description: imozuru調査の保存形式・Box同期・seal・auditの追補。調査開始・取得・終了時の状態記録と、削除しない差分同期を扱う。
---

# research-archive（imozuru amendment）

imozuru本体は編集しない。このスキルは保存形式と同期だけを足す。
形式定義は `references/schema.md`、CLIは `scripts/archive.py`
（Python標準ライブラリのみ）。

## 手順

1. **調査開始時**: `archive.py init ~/research/<話題> --owner-agent <自分の名前>`
   で `topic.json` と `manifest.jsonl` の骨格を作る。owner_agent未指定では止まる。
   既存話題は `archive.py backfill ~/research --owner-agent <名前>` で
   topic.json/manifestを生成する（既存ファイルは書き換えない、statusは原則parked）。
2. **取得のたび**: `archive.py log-fetch ~/research/<話題> --url <URL>
   --path sources/<保存先> [--final-url ...] [--status-code ...]
   [--content-type ...] [--license-or-login public|paywalled|login|unknown]
   [--reacquirable true|false|unknown] [--via ...]` で取得時情報を
   `archive-log.jsonl` へ追記する。imozuruのfetch.py/ingest.pyが記録しない
   final_url等は呼び出し側がここで補う。取れない項目はunknown/nullとし、
   推測で埋めない（final_url・reacquirableは取得時点でしか取れない）。
3. **調査終了時**: `archive.py manifest ~/research/<話題>` と
   `archive.py catalog ~/research` を更新する。
4. **状態**: `seal`（完了・凍結）/`unseal`（parkedへ戻す）/`pin`
   （slim候補から常時除外）/`unpin`。いずれもtopic.jsonを更新するだけで、
   ファイルは消さない。
5. **audit**: `archive.py audit [--root ~/research] [--check-box]`。
   欠落・reacquirable unknown件数・extracts未カバー警告・slim想定削減量・
   Box使用量8GiB超警告を出す。30日経過はレポート提示にだけ使い、
   自動削除の条件にしない。
6. **Box同期**: `archive.py sync ~/research/<話題>`（既定dry-run）。
   配置は `imozuru/<agent>/<話題>/...`＋状態写し
   `imozuru/_state/<agent>/<話題>.topic.json`＋
   `imozuru/_catalog/<agent>.jsonl`。差分のみ、削除なし、共有リンクなし。
   `manifest.jsonl` 自体も同期対象（Box情報反映済みの最終内容を最後に上げる）。
   Box一覧取得に失敗した場合は重複防止のため `--apply` を中止する
   （dry-runは注意書き付きで計画だけ出す）。
   `--apply` は承認ゲート後。初回全量同期apply・cron有効化は別途承認。
   最終更新5分未満はdebounce保留（`--debounce-minutes`で変更可）。
   `slimmed_files` に載るファイルは再アップロードしない（tombstone）。

## 削除について

削除は自動で行わない。`slim` は `--dry-run` のみ（実行モードは無効エラー）、
`purge` は入口のみで常に無効エラー。削除を検討するのはseal/pinの明示状態と
容量トリガー（Box使用量8GB超）のときだけ。明白な海賊版等はBoxに置かない。
法務分類（personal/work/unknown）はタグとして記録し、ブロック条件にしない。
