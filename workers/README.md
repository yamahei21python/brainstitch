# muse-brain 中央実行基盤（B案）— Workers 同期 API と薄いクライアント

GitHub repo=正本 / GHA=バッチ / Cloudflare Workers=同期 API / 各 agent=薄いクライアント。
無料運用前提: 書込は D1、KV は desired キャッシュのみ。Muse 固有の制約は
アダプタ層（hook 登録一覧 JSON の書き出し等）に閉じ込め、ここは素の
REST + MCP（Streamable HTTP JSON-RPC、外部依存なし）だけを持つ。
status には hash とメタデータのみ（本文は API が拒否する）。

## 構成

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
  （D1 `rate_limits`、超過は 429）。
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
