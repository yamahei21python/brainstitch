# brainstitch

複数の AI agent で共有する、スキル・ルール・記憶の SSOT（single source of
truth）を git リポジトリで運用するためのコードとテンプレート。

> **ライセンス: Apache-2.0**（[LICENSE](LICENSE) 参照）。同梱する第三者物は
> [NOTICE.md](NOTICE.md) のとおり各ライセンスに従います。

## 考え方: コードは公開、データは各自

このリポジトリに置くのはコードとテンプレートだけです。記憶・人物ページ・
設定などの実データは各自が **private な instance リポジトリ** を作って
そちらに置きます（「データは他で作ってね」方式）。

- public: `tools/`（コード）、`docs/` `rules/`（文書）、
  `fixtures/sample-instance/`（架空データのサンプル）、`templates/`
- private instance: `agents/`、`memory/`、`config/`、`index/` など実データ一式

秘密（鍵・token・パスワード）は public にも private instance にも書きません。

## 正本の分担

コードとデータで正本を分けます。両方に同じファイルがあっても、
どちらが正かはパスで決まります。

- **公開 repo（ここ）= コード正本**: `tools/`、`workers/`、`tests/`、
  `templates/`、`fixtures/`、汎用の `docs/`・`rules/`・`skills/`・
  `connectors/`・`tools-dist/`。コード変更はここへ直接 commit します。
- **private instance = 実データ正本**: `memory/`、`agents/`、`config/`、
  `index/`、`decisions/`、instance 固有文書（構成記録等）、
  `ownership.yaml`・`AGENTS.md`・`tools-registry/` のような
  instance 値を持つファイル。実データが公開側へ出る経路は作りません。
- instance は公開側コードを **pin 付き取り込み**で使います:
  `tools/import_code.py` が指定 commit のコードパスだけを instance へ
  コピーし、取り込み元 commit と各ファイルの hash を
  `config/code-pin.json` に記録します。実データパスには触れず、
  削除もせず、未commit変更がある対象は上書き前に中止します。
  `.github/workflows/` は schedule 発火を避けるため既定で取り込みません。
  instance 側で先行改変したコードは
  `config/code-import-excludes.txt`（1行1glob）に書くと取り込み対象から
  外れます。上書き対象で instance 側の最終更新が公開側より新しい場合は
  警告が出ます（`--strict` で中止）。
- 旧来の export（private → public）は廃止方向です。
  `tools/export_public.py` は公開側の混入検査ツールとしてのみ残します
  （下記）。

## 導入手順

1. このリポジトリを fork する（または clone する）。
2. 自分用の **private** リポジトリを別に作る（instance）。
3. `fixtures/sample-instance/` の骨格を instance へコピーし、
   `example-agent` や `example-user` などのプレースホルダを自分の値に
   置き換える。サンプルの fact・人物ページは消す。
   （fresh-clone からなら `python3 tools/bootstrap.py --target <instance> --init-git` で
   コードとサンプルをまとめて作れる。同期 API を使う場合の手順は
   `docs/sync-operations.md` を参照。）
4. instance 側で agent の記憶・設定を育てる。コード側の更新は
   pin 付き取り込みで反映する（初回は公開 clone 側から実行）。

   ```sh
   python3 <public>/tools/import_code.py --source <public> --target <instance> --dry-run
   python3 <public>/tools/import_code.py --source <public> --target <instance>
   python3 tools/import_code.py --target . --check   # 取り込み済みコードの改変検知
   ```

5. コード変更は公開 repo へ直接 commit する。instance 側でコードを
   直した場合は、公開側へ移してから取り込み直す（instance 側の
   コード改変は `--check` で検知できる）。

## 混入検査（旧 export）

`tools/export_public.py` は、もともと private 側から公開ツリーを作る
export でしたが、正本分担の確定に伴い**検査ツールとしてのみ**残します。
公開側へ直接 commit する前に、コードパスへ個人情報・秘密が
混入していないかを allowlist＋パターン検査で確認する用途です。
1 件でも検出したら失敗します。

```sh
python tools/export_public.py --repo . --dry-run        # 対象と検査結果だけ表示
```

## 構成

| パス | 内容 |
|---|---|
| `tools/` | 同期・検証・export などのコード |
| `docs/` | 設計・運用文書 |
| `rules/` | 共通ルール文書 |
| `hooks/` | 配布用 git hook |
| `fixtures/sample-instance/` | 架空 agent 1 体分のサンプル instance |
| `templates/` | 公開用 README などのテンプレート |
| `tests/` | テスト |

## 中央実行基盤（統一化の担保）

複数 agent が同じ形で運用できるよう、ロジックは中央に寄せ、各 agent は
「望ましい状態を取得 → ローカル適用 → 実状態を報告」の薄いクライアントに
します。勝手に変えても次回取得で正本に戻り、差分は検知されます。

- git リポジトリ = 唯一の正本（desired state の源泉）
- GitHub Actions = 重い決定論バッチ（curator publish、render、validate、
  export 検査、desired 生成）
- Cloudflare Workers = 同期 API 層（REST 土台 + MCP ラッパー、status は
  hash とメタデータのみで本文は置かない）
- 各 agent = 薄いクライアント（`tools/client.py`）

詳細は `docs/central-architecture.md`、各 agent の導入手順は
`docs/adoption-guide.md`（コピペ手順 + `tools/verify_adoption.py` で検証）
を参照してください。データ形式は Markdown / YAML / JSON + git という開いた
形式で、特定の AI 製品に依存しません。エンジンだけ組み替えてもデータは
そのまま残ります。

## 動作環境と依存

- **Python 3.12 / 3.13**（CI の fresh-clone matrix で検証。テストは `tomllib` を使うため 3.11 以上が前提）
  - 本体（`tools/`）は標準ライブラリ中心。追加依存は `requirements.txt` で pin:
    `python3 -m pip install -r requirements.txt`（PyYAML / cryptography / requests）
  - `cryptography` は GitHub App JWT 署名（`tools/github_app.py`）に必要。無い環境は dry-run のみ
- **Node.js 22 / 24**（Workers API のテスト時のみ: `cd workers && node --test test/*.test.js`。本番は Cloudflare Workers 上で動作）
- **外部 CLI**（用途別。必須は `git` と `bash` だけ）:

| CLI | 必須/任意 | 用途 |
|---|---|---|
| `git` | 必須 | clone / pull / commit / `tools/import_code.py`（pin 取り込み） |
| `bash` | 必須 | hook スクリプト実行（`tools-dist/hooks/*.sh`）と構文検査（`bash -n`） |
| `wrangler` | 任意 | Workers デプロイ（`tools/deploy_worker.py`）と KV 投入（`tools/publish_desired.py --kv`） |
| `systemctl` | 任意 | decisions 投影 timer 等の systemd 管理（無い環境は手動確認） |
| `shellcheck` | 任意 | `tools/doctor.py` の hook 検査（無ければ skip） |
| `node` / `npm` | 任意（開発時） | Workers テスト（Workers 本体の実行は Cloudflare 側） |

- Cloudflare アカウントは任意（Workers / D1 / KV を使う場合のみ。無料枠の範囲で運用）

## 無料運用の前提

- git ホスティングは無料プランの private リポジトリで足りる規模を前提に
  しています。有料サービス必須の構成にはしません。
- 定期実行は手元のマシンの cron / タスクスケジューラ、または無料枠の
  CI で回す想定です。常時稼働の有料サーバーは前提にしません。
- 依存は Python 標準ライブラリ中心で、追加の有料 API キーを必須にしません。
  外部サービスを使う機能は各自の判断で有効化してください。
