# muse-brain 中央実行基盤（B案）— Workers 同期 API と薄いクライアント

GitHub repo=正本 / GHA=バッチ / Cloudflare Workers=同期 API / 各 agent=薄いクライアント。
無料運用前提: 書込は D1、KV は desired キャッシュのみ。Muse 固有の制約は
アダプタ層（hook 登録一覧 JSON の書き出し等）に閉じ込め、ここは素の
REST + MCP（Streamable HTTP JSON-RPC、外部依存なし）だけを持つ。
status には hash とメタデータのみ（本文は API が拒否する）。

## 構成

- `workers/src/version.js` — コード版 `WORKER_VERSION` の単一正本（health / MCP / package.json が一致）
- `workers/src/router.js` — REST + MCP ルーティング（store 注入でテスト可能）
- `workers/src/validate.js` — payload 検証・サーバ側乖離照合（純粋関数）
- `workers/src/auth.js` — Bearer トークンの sha256 照合（hash のみ保存）
- `workers/src/mcp.js` — JSON-RPC 2.0 / tools 4 種
- `workers/src/store-d1.js` — 本番 store（D1 + KV desired キャッシュ）
- `workers/src/store-memory.js` — テスト用 store（同インターフェース）
- `workers/schema.sql` — D1 スキーマ（agents / status_reports / drift_events / drift_proposals）
- `workers/wrangler.toml` — プレースホルダのみ。実 ID はデプロイ時に置換
- `tools/client.py` — agent 側の薄いクライアント（標準ライブラリのみ）
- `tools/agent.env.example` — agent.env 方式の設定雛形
- `tools/publish_desired.py` — desired 生成と KV 配布（`--kv-blobs` で blob 形式）
- `tools/worker_admin.py` — admin CLI（token 発行/無効化/一覧/summary）
- `tools/deploy_worker.py` — 初期デプロイ・staging・rollback 補助

## API

| メソッド | パス | 認証 | 用途 |
|---|---|---|---|
| GET | `/v1/health` | 不要 | 死活確認 |
| GET | `/v1/desired?agent=X` | 自 agent / admin | desired 取得（KV `desired:<agent>`） |
| POST | `/v1/status` | 自 agent / admin | status 報告（D1 へ時系列保存、乖離は drift_events へ） |
| GET | `/v1/status?agent=X&limit=N` | 自 agent / admin（agent 省略は admin のみ） | status 履歴 |
| POST | `/v1/drift-proposal` | 自 agent / admin | 乖離の採用提案（desired 変更の申し出） |
| POST | `/mcp` | 要 | MCP tools: `get_desired_state` / `report_status` / `check_conformance` / `get_status_history` |
| GET | `/v1/admin/agents` | admin | 登録 agent 一覧（hash/token は返さない） |
| POST | `/v1/admin/agents` | admin | agent token 発行・rotate（平文は応答で1回だけ） |
| DELETE | `/v1/admin/agents?agent=X` | admin | agent 無効化 |
| GET | `/v1/admin/summary` | admin | agent 別の最新 conformance・drift 件数・受信時刻・last_used_at |
| GET | `/v1/admin/events?limit=N` | admin | admin 操作の監査ログ（発行/rotate/無効化） |

認証は agent 別 Bearer トークン。Workers 側は `agents.token_sha256` と
sha256 照合するだけなので、平文トークンは各 agent の agent.env にしか無い。
admin は secret `ADMIN_TOKEN_SHA256`（hash のみ）。

- リクエスト署名: 既定で `X-Brain-Timestamp`（±300秒）、`X-Brain-Nonce`
  （16〜64文字、同一 nonce の再利用は 401）、
  `X-Brain-Signature: sha256=<HMAC-SHA256(token, ts\nnonce\nMETHOD\npath\nbody)>`
  が必須（`REQUIRE_REQUEST_SIGNATURE=0` で無効化）。client / worker_admin が自動付与。
- 監査ログ: admin の token 発行/rotate/無効化を `admin_events` に記録。
  status 報告/drift-proposal で `agent_activity.last_used_at` を更新。
- レート制限: agent の POST/DELETE を `RATE_LIMIT_PER_MIN`（既定 60）で制限
  （D1 `rate_limits`、超過は 429）。加えて非公開パス全体（未認証・未知パス
  含む）に IP 単位の試行制限 `IP_RATE_LIMIT_PER_MIN`（既定 120、`cf-connecting-ip`
  基準）を認証・body 読込前に適用する。未認証の未知パスは 401（認証済みのみ 404）。
- status の `conformance` はクライアント申告を採用せず、desired と `measured` を
  サーバ側で再照合した値を保存する（desired 取得不可・不正なら `unknown`）。
  履歴・summary もこの値を返す。
- `GET /v1/desired` は ETag / If-None-Match（304）対応。KV の値が
  `{"$blob":"<sha256>"}` のときは `desired-blob:<sha256>` を解決する。
- status には hash とメタデータのみ（本文系キーは拒否）。

## desired の流れ

`tools/publish_desired.py`（GHA `publish-desired.yml` または手動）が
repo から desired JSON（schema:1）を生成し、`desired/<agent>.json` と
KV key `desired:<agent>` へ配布する。クライアントは API 取得に失敗したら
ローカル repo の `desired/<agent>.json` 等へフォールバックする。
desired の `core_files` は home 相対の固定パス（`key`）、sha256、同期方式
（`method`: symlink/copy/hot）、repo 相対の生成元（`source`）を持つ。

## クライアント

```sh
cp tools/agent.env.example ~/.config/muse-brain/agent.env  # repo 外、chmod 600
# 実値を書いてから:
python3 tools/client.py check    # desired 取得→計測→hash 照合（乖離で exit 2）
python3 tools/client.py report   # POST /v1/status（--dry-run で表示のみ）
python3 tools/client.py repair   # 修復計画のみ（--apply で配布スクリプト・hook・symlink・content-sync copy 修復）
```

自動修復は dry-run 既定。対象は配布スクリプト/hook の配置、symlink 再張り、
content-sync（`method: copy` かつ `enabled: true`）の in-place 上書き。
配置元の hash が desired と一致する場合だけ行い、通常ファイルの symlink 上書き・
削除はしない。

## テスト

```sh
python3 -m unittest discover -s tests -v   # repo ルートから
node --test workers/test/*.test.js         # Workers 側
```

## デプロイ（`tools/deploy_worker.py`、実 ID は repo に書かない）

1. `wrangler d1 create brainstitch-sync` と `wrangler kv namespace create brainstitch-desired`
2. admin トークンを repo 外に生成（例: `~/.config/brainstitch/admin.token`、mode 600）
3. `python3 tools/deploy_worker.py --d1-id <id> --kv-id <id> --admin-token-file <path> --apply`
   — 一時 workdir に実 ID 入り `wrangler.toml` を生成し、schema 適用 →
   `ADMIN_TOKEN_SHA256` 投入 → `wrangler deploy` を実行する（既定は dry-run）。
4. agent トークンは `tools/worker_admin.py issue --agent X --out <path>` で発行
   （応答の平文は 1 回だけ。D1 には sha256 hash のみ保存）。

実 ID・secret は commit しない。`wrangler.toml` はプレースホルダのまま保つ。
デプロイ結果の確認は `worker_admin.py summary` と `/v1/health`。

## デプロイ状態の判別（version 連動）

- コード版の単一正本は `workers/src/version.js` の `WORKER_VERSION`。
  `/v1/health` の `version`、MCP `serverInfo.version`、
  `workers/package.json` の `version` はすべてこれに一致する
  （workers テストが一致を検証する）。
- 更新ルール: `workers/src/` 配下を変更する PR では必ず
  `WORKER_VERSION` と `package.json` を bump する（API 追加・互換を
  壊す変更は minor、修正のみは patch）。bump しないと本番がどの
  コードか health から判別できない。
- `deploy_worker.py --apply` 成功時は、repo 外のデプロイ記録
  （既定 `~/.local/state/brainstitch/deploy-log.jsonl`、
  `--deploy-log <path>` / 環境変数 `BRAINSTITCH_DEPLOY_LOG` で変更可）
  に日時・commit・version・worker 名・staging/dirty を JSONL で
  1 行追記する。rollback も記録する（version は不明のため null）。
  dirty な worktree からの `--apply` は記録の commit が実内容を
  表さないため既定で拒否する（`--allow-dirty` 明示時のみ許可し、
  記録に `dirty: true` が残る）。
- 判別手順: `curl <API base>/v1/health` の `version` を、デプロイ記録の
  最新行（version / commit / 日時）と、対象 commit の
  `workers/src/version.js` に突き合わせる。一致すればその commit が
  本番。health の version が記録より古ければ未デプロイ、新しければ
  記録外のデプロイ（手動 `wrangler deploy` 等）を疑う。

## workflow の順序と前提

- `publish-desired`: curator 完了（`workflow_run`）後に main 先端を
  checkout して配布する。schedule（6h 毎）は curator 失敗・無効化時の
  保険として残す（publish は冪等、concurrency で直列化）。
  secrets 未設定（public repo）では skip する。実 ID 入り wrangler
  config は repo 外（`$RUNNER_TEMP`）に生成し、worktree を dirty に
  しない（`--allow-dirty` は使わない）。
- `drift-watch`: 定期実行は instance（private）側のみ。public 側は
  schedule なしの手動 dispatch のみ（雛形）。前提は secret
  `MUSE_BRAIN_ADMIN_TOKEN`（admin トークン平文）と vars
  `MUSE_BRAIN_API_BASE`。Worker 側は hash のみ
  （secret `ADMIN_TOKEN_SHA256`）を保持し、平文は GitHub secret と
  repo 外保管に限る。未設定時は skip する。
- `curator`（public 側）: 実データ（`agents/`）が無い repo では
  instance ガードで早期終了し、生成物を commit しない。
