<!-- PROTOCOL_BLOCK: 将来の委任指示（delegation brief）の末尾にそのまま貼り付けるテキストブロック -->

## 成果物の受け渡しプロトコル (agy-deliver v1.0)

本タスクの成果物は、以下の受渡プロトコル（agy-deliver）に厳密に従って配置・提出してください。

### 1. 成果物の配置場所
- 生成したすべての成果物ファイルは、作業ディレクトリ直下の `./outbox/` ディレクトリ内に配置してください。
- 例: `./outbox/REPORT.md`, `./outbox/data/results.csv`
- `./outbox/` 以外の場所に置かれたファイルは成果物として認識・回収されません。

### 2. 完了時の必須アクション（マニフェスト生成とDELIVERYブロックの提出）
作業の最終ステップとして、必ず以下のコマンドを実行してください：
```bash
python3 outbox_manifest.py
```
（※スクリプトが存在しない環境の場合は、同等のマニフェスト生成を行ってください）

このコマンドは以下を行います：
1. `./outbox/` 配下を再帰走査し、`outbox/MANIFEST.json` を生成します。
2. 標準出力に以下の形式の `DELIVERY` ブロックを出力します。

出力された `DELIVERY` ブロックを、**あなたの最終報告メッセージの末尾にそのまま貼り付けて**送信してください。

```
DELIVERY-MANIFEST-BEGIN
[{"p":"REPORT.md","b":33869,"s":"<sha256 lowercase hex>"}]
DELIVERY-MANIFEST-END
```

### 3. REEMIT 責務（個別ファイルの再送要求への対応）
後続のメッセージで以下のような再送プロンプトを受信した場合：
```
REEMIT <path>
返信にはプロトコル仕様に従い、REEMIT チャンクブロックのみを含め、説明文などの散文は含めないでください。2MiB超の場合は REEMIT-REFUSED <path> too-large を返してください。
```

- 対象ファイル（`outbox/<path>`）の内容を、以下の REEMIT チャンクフォーマットで返信してください。
- **返信には説明文や挨拶などの散文（prose）を一切含めず、ブロックのみを出力してください。**
- `python3 outbox_manifest.py --reemit <path>` を実行して得られた出力をそのまま返すことで対応可能です。
- ファイルサイズが 2 MiB（2,097,152 バイト）を超える場合は、`REEMIT-REFUSED <path> too-large` とだけ返信してください。

#### REEMIT チャンク仕様
- ファイルの全生バイトを Base64 化し、先頭から 6,000 文字ずつ分割したものをチャンクとします。
- 各チャンク内は 76 文字ごとに改行します。
- フォーマット:
```
REEMIT-BEGIN path=<path> chunks=<総チャンク数> sha256=<sha256>
REEMIT-CHUNK path=<path> index=0
<base64 chunk 0 (76文字改行)>
REEMIT-CHUNK path=<path> index=1
<base64 chunk 1 (76文字改行)>
REEMIT-END path=<path>
```
