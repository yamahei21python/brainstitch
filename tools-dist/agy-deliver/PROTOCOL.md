# PROTOCOL: agy-deliver — Antigravity成果物の確実な受け渡しプロトコル

Version 1.1 (正準仕様書 — Fix round 1 実サービス接続仕様反映版)

## 1. 目的と背景

Antigravity (AGY) の委任実行では、成果物はサーバー側環境内のファイルとして生成されます。しかし、従来の回収メカニズムには以下の既知障害が存在していました（2026-11-04 実測に基づく）：

1. **要約テキストと実成果物の乖離**: 実行完了時の `final` テキストは要約（4,143文字）のみで、実成果物は環境内のファイル（33,869バイト）であり、別個の回収（fetch）が必須だった。
2. **urllib の IncompleteRead 切断**: 既存の `antigravity.py do_fetch` は環境全体の tar スナップショットを urllib で1回だけ GET し、リトライなし。プロキシ経由で切断される既知の事象があった。
3. **成果物マニフェストの欠如**: 到達すべきファイル一覧が存在せず、ファイル欠落を検知できなかった。
4. **環境ストレージの上限**: 環境ストレージ上限（約1GiB）に伴い、セッションが長期化するほど環境全体のスナップショットが肥大化・破損しやすくなる。

`agy-deliver` は、Delegate側（委任先・AGY環境内）とMuse側（委任元・VM環境）の二者間で、成果物の完全性・堅牢性を担保して確実に受け渡すためのプロトコルを定めます。

---

## 2. 前提条件と環境制約

- **Delegate側（AGY環境内）**:
  - Python 3 標準ライブラリのみ使用（外部依存・pip 禁止）。
  - 追加の認証情報は存在せず、導入も禁止。
  - 成果物受け渡しのためのネットワーク仮定を置かない。
- **Muse側（委任元VM）**:
  - Python 3 標準ライブラリ + `curl` + GNU `tar`。
  - AGY サービス API アクセスは実物の代理機構（`/opt/muse/skills/custom-connector-setup/bin` 配下の `dynamic_credentials.add_surrogate_to_request`、connector `custom.gemini`、allowed_hosts `["generativelanguage.googleapis.com"]`）を使用。新規の資格情報ストレージは作成しない。
  - 既存の `antigravity.py` ラッパー（既定パス: `~/workspace/custom-connectors/custom.gemini/bin/antigravity.py`、環境変数 `AGY_WRAPPER_PATH` で指定可能）は変更しない。

---

## 3. Delegate（委任先・AGY環境側）の責務

1. **成果物配置の局所性**:
   - すべての成果物は、環境の作業ディレクトリ直下の `./outbox/` 配下に配置する。
   - `outbox/` 外に置かれたファイルは成果物とみなされない。
2. **マニフェスト生成と最終報告（必須の最終ステップ）**:
   - 作業の最終ステップとして `outbox_manifest.py` を実行する（またはその出力を正確に再現する）。
   - これにより `outbox/` 配下が再帰的に走査され、`outbox/MANIFEST.json`（§4.1）が生成される。
   - コマンド標準出力に表示される `DELIVERY` ブロック（§4.2）を、エージェントの最終メッセージ末尾にそのまま埋め込む。
3. **REEMIT 責務（個別ファイル再送）**:
   - 委任元から `REEMIT <path>`（`outbox/` からの相対パス）を含む追送メッセージを受信した場合、エージェントは指定されたファイルの内容を §4.3 に定めるチャンクブロック形式でのみ返信する。
   - **返信内に説明文や挨拶などの散文（prose）を一切含めないこと。**
   - 2 MiB（2,097,152 バイト）を超えるファイルは、単一行 `REEMIT-REFUSED <path> too-large` のみを返して拒絶する。

---

## 4. データフォーマット仕様

### 4.1 MANIFEST.json フォーマット (`outbox/MANIFEST.json`)

```json
{
  "version": 1,
  "files": [
    {"path": "REPORT.md", "bytes": 33869, "sha256": "4a13...<64桁小文字hex>"}
  ]
}
```

- `path`: `outbox/` からの相対パス。POSIXセパレータ（`/`）を使用。先頭の `./` や `/` は禁止。`..` を含む相対パスや絶対パスは禁止。
- `bytes`: ファイルサイズ（バイト数、整数）。
- `sha256`: ファイル内容の SHA256 ハッシュ値（64桁小文字16進文字列）。
- `MANIFEST.json` 自身は一覧に含めない。
- `outbox/` が空の場合は `"files": []` とする（有効なマニフェスト）。
- 並び順: `path` の昇順でソート。
- 文字コード: UTF-8。

### 4.2 DELIVERY ブロック（最終メッセージ末尾トレーラー）

```
DELIVERY-MANIFEST-BEGIN
[{"p":"REPORT.md","b":33869,"s":"4a13...<64桁小文字hex>"}]
DELIVERY-MANIFEST-END
```

- スナップショット全体が一切取得できなかった場合のフォールバック用マニフェスト。
- 開始行: `DELIVERY-MANIFEST-BEGIN`
- 本文: 各ファイルを 1 オブジェクトとしたコンパクト JSON 配列（余分な空白なし）。キーは `p`（パス）、`b`（バイト数）、`s`（sha256）。`path` 順に整列。
- 終了行: `DELIVERY-MANIFEST-END`

### 4.3 REEMIT チャンクフォーマット

```
REEMIT-BEGIN path=<path> chunks=<n> sha256=<hex>
REEMIT-CHUNK path=<path> index=<0-based i>
<base64, 76文字ごとに改行>
REEMIT-CHUNK path=<path> index=<i+1>
...
REEMIT-END path=<path>
```

- **チャンク分割規則**:
  1. ファイルの全生バイトを Base64 エンコードする（1 つの Base64 文字列とする）。
  2. この Base64 文字列を、末尾を除いて**厳密に 6,000 文字ずつ**に分割する（これがチャンクの単位）。
  3. 各チャンク内の Base64 文字列は、76 文字ごとに改行（`\n`）して出力する。
  4. ※ 0 バイトファイルの場合は `chunks=0` とし、`REEMIT-CHUNK` 行は出力しない。
- **再構成規則**:
  - 受信側パーサーは、各チャンクのペイロード（改行・空白を除去）を `index` 順（0, 1, ..., n-1）に連結し、最後に 1 回だけ Base64 デコードを行う。
  - 同一 `index` で内容が完全に一致する重複チャンク: 許容（破棄して継続）。
  - 同一 `index` で内容が異なる競合チャンク: ハードエラー（`ReemitConflictError`）。
  - `REEMIT-END` 到達時に欠落している `index` がある場合: 不完全（incomplete）シグナル（不正なバイト列は返さない）。
- **散文耐性**:
  - 委任先は散文を含めない規則だが、転送経路等で周囲にテキストが付与された場合でも、パーサーは本文中から REEMIT ブロックを正しく抽出する。
- **拒絶シグナル**:
  - 単一行 `REEMIT-REFUSED <path> too-large`（または指定の理由）を検知した場合、明態の拒絶結果として処理する。

---

## 5. Muse（委任元）の責務と agy_get.py

Muse 側ツール `agy_get.py` は以下の順序で回収および検証を実行します：

```bash
python3 agy_get.py --state <state.json> --out <dir> [options]
  --manifest <path>     # 外部マニフェスト（DELIVERYブロック復元JSONなど）。スナップショット内を上書き
  --reemit on|off       # デフォルト: on
  --max-rounds <n>      # 1ファイルあたりのREEMIT試行上限（デフォルト: 2）
  --attempts <n>        # スナップショットダウンロード試行回数（デフォルト: 5）
  --no-download         # スナップショットをスキップしREEMITへ直行（--manifest 必須）
```

### 5.1 実行ステップ

1. **State 読み込みと状態ポーリング**:
   - state JSON（`interaction_id`, `environment_id`）を読み込む。
   - `GET https://generativelanguage.googleapis.com/v1beta/interactions/{interaction_id}` を interval 15 秒、timeout 既定 1800 秒で繰り返しポーリング。
   - status が終端集合に入るまで待機：
     - OK 集合: `{"completed"}` → 正常完了として進行。
     - BAD 集合: `{"failed", "error", "cancelled", "canceled", "expired"}` → `RuntimeError`（ハードエラー）。
2. **スナップショット取得（2段方式）**:
   - **Hop 1**: 代理認証（surrogate）を付与した urllib GET（リダイレクト無効化）により、署名付きリダイレクト URL（Location）を取得。
     - エンドポイント: `GET https://generativelanguage.googleapis.com/v1beta/files/environment-{environment_id}:download?alt=media`
     - 3xx の Location ヘッダーから署名 URL を取得。署名 URL 側には認証を付与してはならない。
   - **Hop 2**: `curl -fL --retry 0 --max-time 300` で署名 URL を直接ダウンロード。
   - 失敗時は指数バックオフ（5s, 15s, 30s, 60s）を挟み最大 `--attempts` 回リトライ。各試行で署名URLを再取得する。
   - ダウンロード後、`tarfile` として開けるか整合性を検証。
3. **防護的 tar 展開と outbox 検出**:
   - 展開前に `tar.getnames()` を走査し、絶対パス（`/` で始まる）または `..` を含むメンバーが存在した場合は即座にハードエラー（終了コード 1）として中止（何も展開・コピーしない）。
   - 展開後、`MANIFEST.json` を含む `outbox` ディレクトリを検索（最も浅い階層のものを採用）。
4. **期待マニフェストの確定**:
   - `--manifest` が指定されていればそれを優先。なければスナップショット内の `MANIFEST.json` を使用。いずれもなければハードエラー（終了コード 1）。
5. **完全性照合**:
   - マニフェスト内の全エントリについて、ファイル存在・サイズ（バイト数）・SHA256 を検証。合致したファイルのみ `--out` へ相対パスを維持してコピー。
   - `outbox/` 内に存在するがマニフェストに未記載のファイルは `extra` として記録（エラーとはせず、コピーもしない）。
6. **REEMIT による救済**:
   - `--reemit on` の場合、欠損またはハッシュ不一致の各ファイルについてラッパー（`~/workspace/custom-connectors/custom.gemini/bin/antigravity.py`、環境変数 `AGY_WRAPPER_PATH` で指定可能）経由で `continue --prompt "REEMIT <path>\n..."` を実行。
   - 返答テキストからチャンクを抽出し、再構成・SHA256 検証が成功したファイルを `--out` へ書き込む。
7. **RECEIPT.json の出力**:
   - `<out>/RECEIPT.json` を出力：
     ```json
     {
       "complete": true,
       "files": [
         {"path": "REPORT.md", "bytes": 33869, "sha256": "...", "status": "verified", "source": "snapshot"}
       ],
       "extra": [],
       "attempts": {"download": 1}
     }
     ```
8. **終了コード**:
   - `0`: 完全成功（マニフェスト内の全ファイルが検証完了）。
   - `2`: 部分的成功（RECEIPT.json は出力されたが、一部ファイルが欠落または破損）。
   - `1`: ハードエラー（マニフェスト不在、state 不正、セキュリティ違反、認証モジュール不在、ダウンロードおよび REEMIT 双方が不能）。

---

## 6. アダプタ境界

すべての外部 AGY API 通信は `agy_get.py` 内の以下の 2 関数に集約されます：
- `poll_terminal(state: dict) -> dict`
- `download_snapshot(state: dict, dest_path: str) -> None`（実サービスは通常 200 で tar 本体を直接返す。リダイレクト時のみ署名URLを curl で取得）

認証は `/opt/muse/skills/custom-connector-setup/bin` 配下の `dynamic_credentials` を通じて行われ、import に失敗した場合は認証なしで無言続行せずハードエラー（終了コード 1）となります。テスト環境ではこれらをモック／フェイク関数に置き換えることで、ネットワークや実資格情報に一切触れずに完全な検証を実施可能です。
