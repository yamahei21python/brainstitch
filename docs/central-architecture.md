# 中央実行基盤アーキテクチャ

統一化・自動化・OSS化（親チケット #72）の中央実行基盤。設計チケットは #74、
担保設計は #73。

## 構成（B案）

- **GitHub repo = 唯一の正本**。desired state（望ましい状態）は git commit で
  版管理し、Workers 側に正本を作らない。
- **GHA = 重い決定論バッチ**。curator publish（`.github/workflows/curator.yml`、
  6時間毎）、validate、PR CI（`validate-pr.yml`）、export 検査。
- **Cloudflare Workers = 同期API層**（`workers/`）。REST 土台＋MCP ラッパー。
  desired は持たず（deploy clone のローカル生成が正本）、status 受付・保存は
  D1。conformance はクライアント申告をそのまま保存する。
  status には hash とメタデータのみを送り、本文は送らない（サーバ側でも拒否）。
- **各 agent = 薄いクライアント**（`tools/client.py`）。取得→適用→報告のみ。
  agent 固有値は `agent.env` に分離する。

## 無料運用の前提

- GitHub Pro は使わない。private repo の GHA 無料枠（約2,000分/月）と
  Workers 無料枠の範囲で設計する。書込は D1 のみ（KV は使わない）。
- public repo（OSS 側）では Actions 分数と branch protection が無料で使える。
  コード側の保護はそちらで効かせる。
- private 側 main 直接 push は事後検知（validate-audit＋direct-push 監査）のまま。

## OSS の形（データは他で作ってね方式）

- public repo: コード・テンプレートのみ。**コード正本**であり、コード変更は
  ここへ直接 commit する。`tools/export_public.py` は公開側の混入検査
  ツールとしてのみ残す（allowlist＋個人情報検査、1 件でも当たれば止まる）。
  旧 export（private → public）は廃止方向。
- 実データは利用者各自の private instance で作る（`fixtures/sample-instance/`
  が最小サンプル）。**実データ正本**は instance 側で、公開側コードは
  `tools/import_code.py` の pin 付き取り込みで反映する
  （取り込み元 commit と hash は instance の `config/code-pin.json`）。
  pin bump は manifest の手編集でなく必ず実 import で行う（commit だけ
  進めると manifest と実ツリーが乖離し、次回取り込みで巻き戻し警告、
  `--strict` では中止になる）。
- ライセンスは Apache-2.0（LICENSE 同梱）、公開名は brainstitch で確定済み。

## AI 非依存の原則

- データ形式は Markdown/YAML/JSON＋git。特定 AI の内部形式に依存しない。
- 中央 API は REST＋MCP（標準プロトコル）。クライアントは差し替え可能な
  アダプタで、Muse 以外の AI でも運用できる。
- Muse 固有の制約（write ツール必須、hook 登録、wake）はアダプタ層に
  閉じ込め、コア（正本・判定・生成）に入れない。
- スキーマは版管理し（desired/status とも `schema: 1`）、データを残したまま
  中央基盤だけ組み替えられる。

## 移行フェーズ

0. curator 中央化（GHA schedule 本番化、各 agent の curator hook 停止は
   各自導入時。手順は `docs/adoption-guide.md`）
1. desired state 生成（`tools/desired_state.py`。deploy clone のローカル生成が
   正本。書き換え検知は `tools/client.py check`。Workers `/v1/desired` と
   KV 配布は廃止）
2. Workers API 導入済み（status 一元化、停止時は repo 直接取得へフォールバック。
   agent token 発行・無効化・集計は `/v1/admin/*` と `tools/worker_admin.py`）
3. 自動修復（dry-run 既定。クライアントは配布スクリプト・symlink・
   content-sync コピーを修復可能。正本 PR 化は drift-proposal）
4. MCP ラッパー（`workers/` に同居済み）
5. OSS 整備（export、fixture、公開用 README、CONTRIBUTING 等）

## デプロイ手順（Workers）

`workers/README.md` 参照。要点: D1 作成 → `wrangler.toml` の
プレースホルダ置換（実 ID は repo 外の一時設定で扱い commit しない）→
`schema.sql` 適用 → agent 登録（トークンは hash のみ）→ secret 投入
（`ADMIN_TOKEN_SHA256`）→ `wrangler deploy`。Cloudflare アカウントは
実施記録カレンダーと同じ名義。平文トークンは repo 外（`~/.config/` 等、
mode 600）にのみ置く。

## 各 agent の導入

`docs/adoption-guide.md` のコピペ手順どおり。検証は
`tools/verify_adoption.py`。
