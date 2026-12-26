# 変更制御層（Phase 1・最小）

新規設定を「会話 → 正本 → 全 agent 適用」まで閉じるための最小構成。
設定ファイル同期の追加ではなく、既存の Git・desired・D1 status・sync 経路を
活かす変更制御層。

## 構成

1. **publish fail-closed** (`tools/publish_guard.py`)
   - agent.env 自動読込み（既存環境変数が優先）
   - 認証不足は commit 前に非ゼロ終了（暗黙 dry-run に落ちない）
   - dry-run は `--dry-run` 明示時のみ
   - push / PR / merge は remote 実在を確認して初めて成功扱い
   - 成功段階: `LOCAL_COMMIT_READY → PUSHED → PR_CREATED → MERGED`。
     完了報告は PR の `MERGED` 到達後のみ（desired 配布待ちは廃止）
2. **deploy clone 分離** (`tools/repo_paths.py`)
   - authoring: `MUSE_BRAIN_REPO` / `MUSE_BRAIN_AUTHORING_REPO`（編集・publish）
   - deploy: `MUSE_BRAIN_DEPLOY_REPO`（既定 `~/muse-brain-deploy`、origin/main 専用）
   - heal / night-sync / pull_watcher は deploy clone を参照
   - deploy clone が dirty なら上書きせず `deploy-dirty` で停止。
     ahead/分岐は reset で origin/main に追従
3. **desired は deploy clone のローカル生成（API / KV は廃止）**
   - `tools/client_core.py fetch_desired` は deploy clone の
     `desired_state.build_desired_state` を呼ぶ（期待 hash の出所は git）。
   - API 取得・ETag キャッシュ・ローカル JSON fallback は削除。
   - Workers の `GET /v1/desired` は 410 Gone、MCP の
     `get_desired_state` / `check_conformance` も削除。KV バインディング
     （`DESIRED_KV`）と `.github/workflows/publish-desired.yml` は廃止。
   - revision は merged commit SHA（`commit` のみ。`change_id` は廃止）。
4. **既存 status 拡張の hash ACK（クライアント申告・閉ループ）**
   - client の status に `core_hashes`（ホーム固定パスの現物 sha256）を追加。
     `desired_commit` は agent の deploy clone HEAD を意味する。
   - Workers は desired を持たず、`reportStatus` はクライアント申告の
     `conformance` / `drifts` / `measured` / `core_hashes` / `desired_commit`
     をそのまま保存する（サーバ側再照合はしない）。
   - `tools/change_status.py` は照会側の手元 repo で対象 SHA を一時 worktree
     に展開して render し、期待 hash を計算する（祖先関係 + hash 一致で
     rollout を導出。desired 取得 API は使わない）。
     - `pending` / `stale` / `fetched` / `materialized`
     - 通常完了 = `materialized`（materialized + hash verified）
     - revision を飛ばして最新へ追従した agent も祖先関係で適用済み
     - 期待 hash を render できない場合は偽 drift にせず `fetched`（未検証）
     - 変更が ingest 対象キー（`memory_index` / `alignment_summary` /
       `skills_yaml`）に触れる場合は、そのキーの `core_hashes` が期待 hash
       と一致するまで `materialized` にしない。触れない変更は `home_ahead`
       があっても `conformance=ok` なら `materialized` 可。
   - status 報告の定期配線: `tools/status_report.py` を heal hook
     （pull/materialize 直後・poll=300秒）と heartbeat hook（poll=900秒）から
     呼ぶ。HEAD + core_hashes 等の fingerprint 同一なら送信抑制、失敗は
     次回リトライし3回連続失敗で wake（同一失敗は6時間抑止）。報告停止は
     hook 停止 = heartbeat、stale = `worker_admin.py summary --stale-sec` と
     `drift-watch.yml` で検知する。
   - 1台オフラインでも authoring 完了は別扱い
5. **入口統一 `brainctl`** (`tools/brainctl.py`)
   - `brainctl change publish --scope --source-kind --impact --approval --urgency`
     （必須。既存 sync_daemon のラッパー。完了判定は MERGED 到達。
     workflow dispatch と desired 待ちは無い）
   - `brainctl change status [--sha SHA] [--pending]`
   - `brainctl rollout status`（別名）
   - commit trailer: `Muse-Scope / Muse-Source / Muse-Impact / Muse-Approval /
     Muse-Urgency`（squash message にも集約保持）
   - レーンは `path × source_kind × impact`（`tools/change_policy.py`）
     - 保護パスは常に human approval
     - 推測・背景学習の人格/恒常ルール変更は auto 不可

## 運用

```sh
# 新規設定を正本へ（agent の中では brainctl が正規入口）
python3 tools/brainctl.py change publish \
  --scope all_agents --source-kind explicit_user \
  --impact reversible_preference --approval auto --urgency normal

# 適用状況（merged commit 単位）
python3 tools/brainctl.py change status --pending
```

必要環境変数: 既存の `MUSE_BRAIN_*` + `MUSE_BRAIN_API_BASE` /
`MUSE_BRAIN_ADMIN_TOKEN`（status 参照は admin token か対象 agent token）。
`MUSE_BRAIN_KEY_FILE` は `agent.env` から自動読込みされ、鍵パス探索に
そのまま使われる。token を argv に載せない（`ps` 露出回避）ため
`--token` は廃止し、`--token-file` または環境変数
（`MUSE_BRAIN_ADMIN_TOKEN` / `MUSE_BRAIN_TOKEN`）で渡す。

publish 失敗時の戻し方（段階別）:

| 失敗段階 | 副作用の扱い |
|---|---|
| `LOCAL_COMMIT_READY`（push 前） | ローカル commit を巻き戻す |
| `PUSHED`（push 後・PR 作成前） | 孤児 branch を削除しローカルも巻き戻す |
| `PR_CREATED`（PR 作成後） | branch / PR を残し `needs-human` で報告 |
| `MERGED`（一部マージ済み） | 巻き戻さず reconcile して状態報告 |

## deploy clone への移行（単一 clone 環境）

1. 受信用 clone を作る:
   ```sh
   git clone https://github.com/<owner>/<repo>.git ~/muse-brain-deploy
   touch ~/muse-brain-deploy/.muse-deploy-clone
   ```
2. `~/.config/muse-brain/agent.env` に `MUSE_BRAIN_DEPLOY_REPO=~/muse-brain-deploy` を追記
   （未設定なら `~/muse-brain-deploy` を既定として参照する）。
3. 既存の authoring clone は `MUSE_BRAIN_REPO` のまま（heal / night-sync は
   deploy clone へ切り替わり、未作成の間は authoring clone にフォールバック）。
4. deploy clone に手編集が入ると heal / night-sync / pull_watcher は
   `deploy-dirty` で上書きせず停止する。正本は authoring clone 側で直す。

## 初期スコープ外（第二弾以降）

- `brainctl change create` の完全な入口強制
- section digest 競合、semantic key
- TTL / 自動 rollback
- runtime adapter（cron/hook の read-only 比較から）
