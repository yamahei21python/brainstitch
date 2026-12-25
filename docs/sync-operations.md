---
description: desired 配布・Workers admin・クライアント定期実行・監視を設定するときに読む。
---
# 同期運用（desired 配布 / Workers 管理 / client 定期実行）

repo=正本、GHA=バッチ、Workers=同期 API、各 agent=薄いクライアント。
ここでは instance 側の配線（secrets / token / cron）を扱う。実 ID・secret は
repo に書かない。

## 1. Workers 初期デプロイ

```sh
# 1) D1 / KV 作成（初回のみ。ID は画面出力から控える）
python3 tools/deploy_worker.py --provision-d1 brainstitch-sync \
  --provision-kv brainstitch-desired --apply

# 2) admin トークンを repo 外に生成（mode 600）
python3 - <<'PY'
import secrets, pathlib
p = pathlib.Path.home() / ".config/brainstitch/admin.token"
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(secrets.token_urlsafe(32) + "\n")
p.chmod(0o600)
PY

# 3) dry-run で計画確認 → --apply で schema/secret/deploy
python3 tools/deploy_worker.py --d1-id <D1_ID> --kv-id <KV_ID> \
  --admin-token-file ~/.config/brainstitch/admin.token
python3 tools/deploy_worker.py --d1-id <D1_ID> --kv-id <KV_ID> \
  --admin-token-file ~/.config/brainstitch/admin.token --apply
```

`wrangler.toml` はプレースホルダのまま。実 ID は一時 workdir にだけ書く。
deploy 後の確認: `curl https://<worker>.workers.dev/v1/health`。

## 2. agent トークン発行

```sh
python3 tools/worker_admin.py --api-base https://<worker>.workers.dev \
  issue --agent example-agent --out ~/.config/brainstitch/example-agent.token
python3 tools/worker_admin.py --api-base ... list
python3 tools/worker_admin.py --api-base ... revoke --agent example-agent
python3 tools/worker_admin.py --api-base ... summary --stale-sec 3600
python3 tools/worker_admin.py --api-base ... events --limit 50
```

- 平文トークンは `issue` 応答で 1 回だけ返る。`--out` 指定時は mode 600 で
  保存し、画面には出さない。D1 には sha256 hash のみ保存。
- admin トークンは `--token-file` / `MUSE_BRAIN_ADMIN_TOKEN_FILE` /
  `~/.config/brainstitch/admin.token` から読む。値は出力しない。
- token 発行/rotate/無効化は `admin_events` に監査記録される（`events` で表示）。
  status 報告/drift-proposal で `agent_activity.last_used_at` を更新し、
  `summary` の `last_used_at` で未使用 token を棚卸しできる。

## 3. desired 配布

```sh
# ローカル生成（repo/desired/<agent>.json）
python3 tools/publish_desired.py --repo . --all

# KV へも投入（wrangler の実設定ファイルを repo 外に用意）
python3 tools/publish_desired.py --repo . --all --kv \
  --wrangler-config /path/to/wrangler.toml

# 計画だけ
python3 tools/publish_desired.py --repo . --all --kv \
  --wrangler-config /path/to/wrangler.toml --dry-run
```

- desired `core_files` は home 相対 `key`、`sha256`、`method`、repo 相対
  `source` を持つ。client の自動修復はこの `source` と hash を照合する。
- `--kv-blobs` は content-addressable blob（`desired-blob:<sha256>`）と
  ポインタ（`desired:<agent>` = `{"$blob":"<sha256>"}`）で投入する。
  Workers はポインタを解決して返す。既存の inline 形式も解釈可。
- `--prune-blobs`（要 `--all --kv --kv-blobs`）は参照されない
  `desired-blob:*` を削除する。blob には KV metadata `created_at` が
  付き、`--prune-grace-sec`（既定 3600 秒）以内に作成された blob は
  同時実行中の別 publish とみなして残す（pointer 孤立防止）。
  worktree が dirty なら既定で配布を拒否（`--allow-dirty` で許可）。
- GHA で自動配布する場合は repo secrets に `CLOUDFLARE_API_TOKEN`,
  `CLOUDFLARE_ACCOUNT_ID`, `BRAIN_D1_ID`, `BRAIN_KV_ID` を設定する
  （`.github/workflows/publish-desired.yml`。未設定なら skip）。

### モジュール構成（2026-12 分割）

- `client.py`（CLI/`run_check`）→ `client_core`（設定・desired 取得/検証）/
  `client_measure`（計測・drift・status）/ `client_repair`（計画・lock・backup・適用）
- `link.py`（CLI）→ `link_render`（対応表・render・INDEX 圧縮）/
  `link_sync`（symlink・content-sync・heal・bootstrap・verify）
- `curate.py`（CLI/`process_inbox`）→ `curate_store` / `curate_handlers` /
  `curate_index` / `curate_issues`
- 各 CLI は旧 API を再 export（既存呼び出し互換）。
- `semantic_lane.py summary --repo .`: facts の決定論要約と矛盾候補
  （`duplicate_claim` / `negation_conflict` / `value_conflict` /
  `duplicate_source`）を JSON 表示。`--conflicts-only` で候補のみ。

### schema 2 への移行

desired の `schema` は 2（`core_files[].enabled` を追加）。client / Workers は
schema 1 と 2 の両方を受け付けるが、旧 repo 相対 key（`build/` `agents/`
`ownership.yaml` 等）は schema 1 でも拒否する。旧 desired が残る場合は
`publish_desired.py --all` で再生成・配布する。

## 3-b. リクエスト署名 / レート制限 / ETag

- Workers（既定 `REQUIRE_REQUEST_SIGNATURE != "0"`）は、
  `Authorization: Bearer <token>` に加えて次のヘッダを要求する:
  - `X-Brain-Timestamp`: UNIX 秒（±300 秒を許容）
  - `X-Brain-Nonce`: 16〜64 文字（`[A-Za-z0-9_-]`）。同一 nonce の再利用は
    401 `replayed request`（`request_nonces` テーブルで拒否、期限は 600 秒）
  - `X-Brain-Signature`: `sha256=<hex(HMAC-SHA256(token,
    "<ts>\n<nonce>\n<METHOD>\n<path?query>\n<body text>"))>`
  `tools/client.py` と `tools/worker_admin.py` は自動付与する（`tools/brain_api.py`）。
  無効化は Worker の環境変数 `REQUIRE_REQUEST_SIGNATURE=0`。
- レート制限: agent の POST/DELETE は分あたり `RATE_LIMIT_PER_MIN`（既定 60）
  を超えると 429。D1 の `rate_limits` テーブルで窓を数える。非公開パス全体
  （未認証・未知パス含む）には IP 単位の試行制限 `IP_RATE_LIMIT_PER_MIN`
  （既定 120）を認証・body 読込前に適用する（`cf-connecting-ip` 基準）。
- ETag: `GET /v1/desired` は `ETag` を返し、`If-None-Match` 一致で 304。
  client は `~/.cache/muse-brain/desired-<agent>.{json,etag}` にキャッシュし、
  304 ではキャッシュを使う（`MUSE_BRAIN_CACHE_DIR` で変更可）。

## 3-c. staging / rollback

```sh
# staging worker（<name>-staging）へ deploy
python3 tools/deploy_worker.py --d1-id <ID> --kv-id <ID> \
  --admin-token-file ~/.config/brainstitch/admin.token --staging --apply
# 前バージョンへ rollback（同 config の worker 名で実行）
python3 tools/deploy_worker.py --d1-id <ID> --kv-id <ID> --rollback --apply
```

いずれも `--apply` なしは dry-run でコマンド計画のみ表示する。
staging は worker 名（`<name>-staging`）とコードのみ分離し、D1/KV は同じ ID を
共有する（本番データへ書込む）。完全分離が必要なら別 D1/KV の ID を渡す。

## 3-d. instance 移行メモ

- GitHub App の既定名は `muse-brain-bot-<agent>`、鍵は
  `~/.config/muse-brain/app-<agent>.pem`。従来の個別名を使っている instance は
  `tools/github_app.py` の `APP_NAMES` / `KEY_FILES` を上書きするか、
  ファイル名を新既定へ合わせる（合わないと dry-run に落ちる）。
- content-sync の `enabled: false` の固定パスは、client の自動修復（copy）も
  行わない（drift 検出のみ）。`config/modes.yaml` の `sync` を参照。

## 4. クライアント定期実行

`agent.env`（`tools/agent.env.example` 参照）を `~/.config/muse-brain/agent.env`
に置き、mode 600 にする。定期実行の雛形:

- cron: `templates/cron/muse-brain-client.cron`
- macOS launchd: `templates/launchd/com.example-agent.muse-brain-client.plist`
- systemd: `templates/systemd/muse-brain-client.service` + `.timer`

```sh
python3 tools/client.py check     # 取得→計測→照合（乖離 exit 2）
python3 tools/client.py report    # check + POST /v1/status
python3 tools/client.py repair    # 修復計画（--apply で実施）
```

安全修復の対象: 配布スクリプト配置、hook スクリプト配置、symlink 再張り、
content-sync（`method: copy` かつ `enabled: true`）の in-place 上書き。生成元
hash が desired と一致する場合のみ実施し、通常ファイルの symlink 上書き・削除は
しない。`repair --apply` は `client.lock` で同時実行を排他し、
`--backup-dir DIR` 指定時は上書き前に既存ファイルを `*.bak`（mode 600）へ退避する。

## 5. 監視

```sh
python3 tools/worker_admin.py summary --stale-sec 3600
```

- `conformance`: `ok` / `drift` / `unknown`（status 未報告、または desired
  取得不可でサーバ側照合できない status）。値はクライアント申告ではなく
  POST /v1/status 時にサーバ側で desired と `measured` を再照合した結果。
- `drift_count`: 最新 status の乖離件数
- `stale`: 最終受信が閾値より古い（status 未報告も stale）

`/v1/admin/summary` は admin 認証のみ。status には hash とメタデータだけが
入り、本文は API が拒否する。

`.github/workflows/drift-watch.yml` は secrets `MUSE_BRAIN_ADMIN_TOKEN` と
variables `MUSE_BRAIN_API_BASE` がある環境で 2 時間毎に summary を確認し、
drift / unknown / stale があれば Issue を起票する（未設定なら skip）。
