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

## API

| メソッド | パス | 認証 | 用途 |
|---|---|---|---|
| GET | `/v1/health` | 不要 | 死活確認 |
| GET | `/v1/desired?agent=X` | 自 agent / admin | desired 取得（KV `desired:<agent>`） |
| POST | `/v1/status` | 自 agent / admin | status 報告（D1 へ時系列保存、乖離は drift_events へ） |
| GET | `/v1/status?agent=X&limit=N` | 自 agent / admin（agent 省略は admin のみ） | status 履歴 |
| POST | `/v1/drift-proposal` | 自 agent / admin | 乖離の採用提案（desired 変更の申し出） |
| POST | `/mcp` | 要 | MCP tools: `get_desired_state` / `report_status` / `check_conformance` / `get_status_history` |

認証は agent 別 Bearer トークン。Workers 側は `agents.token_sha256` と
sha256 照合するだけなので、平文トークンは各 agent の agent.env にしか無い。
admin は secret `ADMIN_TOKEN_SHA256`（hash のみ）。

## desired の流れ

GHA（生成側、別担当）が repo から desired JSON（schema:1）を生成し、
KV key `desired:<agent>` へ put する。クライアントは API 取得に失敗したら
ローカル repo の `desired/<agent>.json` 等へフォールバックする。

## クライアント

```sh
cp tools/agent.env.example ~/.config/muse-brain/agent.env  # repo 外、chmod 600
# 実値を書いてから:
python3 tools/client.py check    # desired 取得→計測→hash 照合（乖離で exit 2）
python3 tools/client.py report   # POST /v1/status（--dry-run で表示のみ）
python3 tools/client.py repair   # 修復計画のみ（--apply で配布スクリプト配置・symlink 張り直し）
```

自動修復は dry-run 既定で、対象は配布スクリプト配置と symlink 張り直しのみ。
通常ファイルの上書き・削除はせず、配置元の hash が desired と一致する場合だけ配置する。

## テスト

```sh
python3 -m unittest discover -s tests -v   # repo ルートから
node --test workers/test/*.test.js         # Workers 側
```

## デプロイ（未実施。coordinator が行う）

1. D1 データベースと KV namespace を作成し、`wrangler.toml` のプレースホルダを置換
2. `wrangler d1 execute muse-brain-sync --remote --file=workers/schema.sql`
3. agent ごとにトークンを発行し、`agents` へ sha256 hash のみ INSERT。
   平文は各 agent の agent.env へ配布
4. `wrangler secret put ADMIN_TOKEN_SHA256`（admin トークンの hash）
5. `wrangler deploy`
