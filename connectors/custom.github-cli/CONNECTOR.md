# Github Cli

- `custom.github-cli` は、ユーザーの GitHub fine-grained PAT を使って GitHub REST API（`api.github.com` のみ）に接続する。システムの GitHub コネクタに無い Actions 系の操作（実行一覧・詳細・起動・キャンセル・再実行）を担う。

- 実行ヘルパーは `~/workspace/custom-connectors/custom.github-cli/bin/github_api.py` で、サブコマンド形式で API を呼ぶ。

## Connect

- 接続は `credentials.request_api_access` で登録済み。同じ詳細で再接続すること。

```json
{
  "provider": "github-cli",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.github.com"]
}
```

- 会話で最初に使う前に、無害な読み取りで疎通を確認すること。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py user
```

## Credentials

- 資格情報は登録済み接続が保持する。ヘルパーは `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py` を import し、`hsurr:` サロゲートを載せて送る。実トークンへは、登録済みホストへの承認済みリクエストでのみ Muse が差し替える。

- キーやトークンをこのドキュメント、ヘルパー、コマンド引数、環境変数、ログに書かない。ユーザーにチャットで貼らせない。

- 認証付きリクエストではリダイレクトを無効に保つ。

- 401 や 403 が返ったら、まずリクエスト側を確認する。資格情報が付いているか、ホストが登録済みか、配置とスコープが合っているかを見る。

- 資格情報を載せたリクエストでも拒否された場合に限り、上の詳細で `credentials.request_api_access` を `"reconnect": true` で呼び直す。

## 接続確認（検証済み）

- `GET /user` でトークンの所有者を確認する読み取り専用操作。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py user
```

- 2026-10-26 に検証済み。`login: example-user21python` が返った。

## Actions 実行一覧（検証済み）

- リポジトリの直近のワークフロー実行を新しい順に返す。`--limit` のデフォルトは 10。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py runs OWNER REPO --limit 10
```

- 出力は各実行の `id`、`run_number`、`status`、`conclusion`、`event`、`head_sha`、`created_at`、`url`。2026-10-26 に bukken-search で検証済み（Scrape #19 が in_progress と返った）。

## Actions 実行詳細（検証済み）

- 実行1件とそのジョブ・ステップ一覧を返す。2026-10-26 に bukken-search の python-test 実行（jobs 空の起動失敗）の確認で検証済み。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py run OWNER REPO RUN_ID
```

## Actions ログ取得（検証済み）

- 実行全体またはジョブ単位のログ zip をダウンロードして展開する。デフォルトの保存先は `~/workspace/scratch/gh-logs/<種別>-<ID>/` で、ステップごとの `.txt` が入る。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py logs OWNER REPO RUN_ID
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py job-logs OWNER REPO JOB_ID
```

- API は署名付き URL へリダイレクトを返す。認証付きリクエストは追従せず、Location だけを受け取ってから認証なしで取得する（署名付き URL は認証不要）。2026-10-26 に Python CI 実行のログで検証済み（smoke の実行ログ本文まで読めた）。

## ワークフロー起動・キャンセル・再実行（一部検証済み）

- いずれも状態を変える操作。ユーザーの指示があるときだけ使う。
- `dispatch` は 2026-10-26 に検証済み（ene の test_auth.yml を起動、HTTP 204）。`cancel` / `rerun` は未検証。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py dispatch OWNER REPO WORKFLOW_FILE --ref main --input key=value
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py cancel OWNER REPO RUN_ID
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py rerun OWNER REPO RUN_ID
```

## 汎用 API 呼び出し（検証済み）

- 専用サブコマンドが無い操作は `api` で直接呼ぶ。パスは `/` から始める。2026-10-26 に Contents API の PUT で `.github/workflows/python-test.yml` を main へ書き換えて検証済み（システムの GitHub App では 403 になるワークフローファイルも、この PAT 経由なら書ける）。同日に Actions secrets の GET（一覧）／public-key 取得／PUT（libsodium sealed box 暗号化、実施は `~/nblm-vm/sync_secret.py`）も検証済み。

```text
python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py api GET /repos/OWNER/REPO
```

## Recover from errors

- 変更系の呼び出しが失敗またはタイムアウトしたら、再試行の前に読み取りで現状を確認する。最初のリクエストが実は完了していることがある。

## Limits

- 認証付き接続先は `api.github.com` のみ。ログ取得だけは、API が返した署名付き URL を認証なしで取得する。

- トークンの権限範囲はユーザーが発行時に選んだ内容に従う（2026-10-26 の発行では All repositories と全リポジトリ権限が本人の選択）。

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
