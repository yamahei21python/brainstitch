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

## 導入手順

1. このリポジトリを fork する（または clone する）。
2. 自分用の **private** リポジトリを別に作る（instance）。
3. `fixtures/sample-instance/` の骨格を instance へコピーし、
   `example-agent` や `example-user` などのプレースホルダを自分の値に
   置き換える。サンプルの fact・人物ページは消す。
   （fresh-clone からなら `python3 tools/bootstrap.py --target <instance> --init-git` で
   コードとサンプルをまとめて作れる。同期 API を使う場合の手順は
   `docs/sync-operations.md` を参照。）
4. instance 側で agent の記憶・設定を育てる。コード側の更新は fork から
   取り込む。
5. コード側へ変更を公開したい場合は、instance から直接出さず、
   export スクリプトで検査を通したものだけを出す（下記）。

## 公開用 export

private 側から公開ツリーを作る場合は allowlist 方式の export を使います。
既定では何も出さず、許可したパスだけを対象にし、個人情報・秘密パターンを
1 件でも検出したら失敗して出力先を作りません。

```sh
python tools/export_public.py --repo . --dry-run        # 対象と検査結果だけ表示
python tools/export_public.py --repo . --out ../public  # 検査 clean のときだけ書く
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

## 無料運用の前提

- git ホスティングは無料プランの private リポジトリで足りる規模を前提に
  しています。有料サービス必須の構成にはしません。
- 定期実行は手元のマシンの cron / タスクスケジューラ、または無料枠の
  CI で回す想定です。常時稼働の有料サーバーは前提にしません。
- 依存は Python 標準ライブラリ中心で、追加の有料 API キーを必須にしません。
  外部サービスを使う機能は各自の判断で有効化してください。
