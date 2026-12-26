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
   - 成功段階: `LOCAL_COMMIT_READY → PUSHED → PR_CREATED → MERGED →
     DESIRED_GENERATED`。完了報告は `DESIRED_GENERATED` 確認後のみ
2. **deploy clone 分離** (`tools/repo_paths.py`)
   - authoring: `MUSE_BRAIN_REPO` / `MUSE_BRAIN_AUTHORING_REPO`（編集・publish）
   - deploy: `MUSE_BRAIN_DEPLOY_REPO`（既定 `~/muse-brain-deploy`、origin/main 専用）
   - heal / night-sync / pull_watcher は deploy clone を参照
   - deploy clone が dirty なら上書きせず `deploy-dirty` で停止。
     ahead/分岐は reset で origin/main に追従
3. **main push で desired 即時生成**
   - `.github/workflows/publish-desired.yml` に `push: branches: [main]` 追加
   - revision は連番ではなく merged commit SHA（`change_id`）
4. **既存 status 拡張の hash ACK**
   - client の status に `core_hashes`（ホーム固定パスの現物 sha256）を追加
   - `tools/change_status.py` が git 祖先関係 + hash 一致から rollout を導出
     - `pending` / `stale` / `fetched` / `materialized`
     - 通常完了 = `materialized`（materialized + hash verified）
     - revision を飛ばして最新へ追従した agent も祖先関係で適用済み
   - 1台オフラインでも authoring 完了は別扱い
5. **入口統一 `brainctl`** (`tools/brainctl.py`)
   - `brainctl change publish --scope --source-kind --impact --approval --urgency`
     （必須。既存 sync_daemon のラッパー）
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

## Phase 2 土台（未配線・既定 off）

Phase 1 の実行経路・契約は変えず、後から小さく配線できるよう独立
モジュールだけ先に置いた。Phase 1 モジュール（publish_guard /
sync_daemon / repo_sync / brainctl / change_policy / change_status）は
これらを import しない（契約テストで固定）。有効化は環境変数
`MUSE_BRAIN_CHANGE_FEATURES`（カンマ区切り、小文字完全一致）でのみ
行い、既定は全 off。未知の名前は無視する。この環境変数は agent.env
の自動読込対象（`AUTO_ENV_KEYS`）には含めない。

- `tools/change_features.py`: feature flag（`create_entry` /
  `section_digest` / `ttl_rollback` / `runtime_adapter`）
- `tools/phase2/create.py`: `change create` 入力検証（必須分類・未知
  フィールド拒否・既存 policy 再適用・paths は文字列配列必須・
  ttl/expires_at 形式検証）。`note` / `ttl` / `expires_at` は
  Phase 1 の commit trailer には出ないので、配線時は change state /
  desired 側へ渡す
- `tools/phase2/sections.py`: Markdown セクション digest と 3-way
  競合検出。見出し階層は (level, title) スタック、同名見出しは
  出現順 `[#2]` で一意化、fenced code block は CommonMark 準拠の
  同種・同長以上で閉じる。親本文と子見出しは別キー
- `tools/phase2/ttl.py`: TTL（`12h` / `7d` / `30m`、上限 3650d）と
  `expires_at` の期限判定。キー存在時の不正値（空・0・過大・型違い）
  （キー存在で値 None を含む）と created_at 欠落は fail-closed
  （`TtlError`）。`create.py` は `PolicyError` に変換して返す
- `tools/phase2/runtime.py`: 期待エントリと実測エントリの read-only
  差分（missing / changed / extra / duplicates / invalid）。key 欠落・
  重複・型不一致（dict/list 内の True と 1 等も再帰的に厳密比較）も
  差分として報告。書き換えはしない

配線予定: `create` は brainctl 入口、`sections` は publish 前の競合
事前判定、`ttl` は publish_guard の自動 rollback 判定、`runtime` は
`brainctl change status` の追加情報。3台 rollout 完了後に feature
flag 単位で有効化する。
