# research-archive スキーマ定義

読み手は未知キーを無視すること（将来の項目追加に耐える）。
日時はいずれもISO 8601・タイムゾーン付き。

## topic.json（話題ごと、`~/research/<話題>/topic.json`）

| キー | 型 | 意味 |
|---|---|---|
| `schema_version` | int | 現在1 |
| `topic` | string | 話題フォルダ名 |
| `owner_agent` | string | 所有エージェント名。同期applyの必須条件 |
| `status` | `active`\|`watching`\|`parked`\|`sealed` | active→parked→sealedが基本。watchingは新着見張り中。unsealでsealed→parked |
| `pinned` | bool | trueならslim候補から常に除外 |
| `created_at` / `last_touched_at` / `sealed_at` | string\|null | sealed_atは未sealならnull |
| `legal_class` | `personal`\|`work`\|`unknown` | 分類タグ。ブロック条件にしない |
| `tags` | string[] | |
| `slimmed_files` | string[] | slim化した相対パス。同期は再アップロードしない（tombstone） |
| `box_path` | string\|null | 例 `imozuru/MacMuse/<話題>`。未同期ならnull |

status/pinnedの変更はCLI経由のみ。変更のたびlast_touched_atを更新する。

## manifest.jsonl（ファイル台帳、1行1ファイル、path順）

対象は話題フォルダ内の全ファイル（topic.json、manifest.jsonl自体、
ロックファイル等の作業ファイルを除く。archive-log.jsonlは含む）。
IDはsha256。manifestが正本で、corpus.jsonlは正本にしない。

| キー | 型 | 意味 |
|---|---|---|
| `path` | string | 話題フォルダからの相対パス |
| `sha256` / `size` | string / int | 実ファイルから計算 |
| `url` / `final_url` / `fetched_at` / `status_code` / `content_type` | 各\|null | 取得記録がある場合。無ければnull |
| `license_or_login` | `public`\|`paywalled`\|`login`\|`unknown` | |
| `reacquirable` | `true`\|`false`\|`unknown` | 取得時に判定。後から推測で埋めない |
| `provenance` | string\|null | 出所の短い記述 |
| `extract_coverage` | string[] | extracts.jsonで引用されるclaim識別子。無ければ[] |
| `box_file_id` / `box_etag` / `box_sha1` / `synced_at` | 各\|null | 未同期ならnull |
| `state` | `present`\|`slimmed`\|`trashed` | 初期値present |

生成はfetch-log.jsonl／corpus.jsonl／archive-log.jsonlと実ファイルの突き合わせ
（archive-log優先）。再実行しても安定（冪等）。

## archive-log.jsonl（取得時記録、追記専用）

`archive.py log-fetch` が1行追記する。既存行は書き換えない。
flockで同時追記の破損を防ぐ。

キー: `url`, `final_url`, `fetched_at`, `status_code`, `content_type`,
`license_or_login`, `reacquirable`, `path`（保存先相対パス）,
`sha256`, `size`, `via`（取得経路）。

## index.jsonl / CATALOG.md（横断カタログ）

`archive.py catalog` が `~/research/index.jsonl` と `~/research/CATALOG.md`
を生成する。1話題1行: `topic`, `owner_agent`, `status`, `pinned`,
`legal_class`, `tags`, `file_count`, `total_bytes`, `sources_bytes`,
`last_touched_at`, `has_extracts`, `has_topic_json`。
topic.jsonが無い話題は警告として明示する。

Box側はエージェント別ファイル `imozuru/_catalog/<agent>.jsonl` とし、
他エージェントのカタログを上書きしない。マージ表示は読み手側で行う。
状態写しは `imozuru/_state/<agent>/<話題>.topic.json`
（slimmed_files＝tombstoneを含む共有状態）。

## 同期チェックポイント

`<話題>/.archive-sync-checkpoint.json` に同期済み
`{path: {sha256, box_file_id, synced_at}}` を記録し、途中失敗時は
再実行で続きから再開する。manifestには含めない作業ファイル。
