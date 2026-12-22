# NOTICE

本リポジトリ自体は Apache License 2.0（[LICENSE](LICENSE)）。
以下は同梱・参照する第三者由来物の出所とライセンス表示の一覧
（2026-12-22 実測で確定）。著作者名・上流 URL の正確な表記は
各同梱物の表示ファイル（LICENSE / UPSTREAM.md / SKILL.md
frontmatter）が正本であり、本ファイルはその索引である。
「未確認」はリポジトリ内に表示が無く、来歴を確認できなかったもの。

## 同梱している第三者由来物（確認済み 3 件）

| 場所 | 物 | 出所の表示 | ライセンス |
|---|---|---|---|
| `skills/last30days/`（214 ファイル） | last30days skill v5.1.0 | `SKILL.md` frontmatter に上流リポジトリ URL・作者 | MIT（frontmatter 宣言、ライセンス文 `LICENSE` 同梱）。ローカル改変は `LOCAL_NOTES.md` に記録 |
| `skills/muse-xkit/`（23 ファイル） | muse-xkit | `README.md` / `pyproject.toml` に上流リポジトリ URL | MIT（`LICENSE` 同梱）。ローカルルールは `LOCAL_NOTES.md` |
| `skills/imozuru/`（36 ファイル） | imozuru v2.3.3 | `UPSTREAM.md` に上流 URL・導入 commit・導入日 | MIT（`UPSTREAM.md` 明記、ライセンス文 `LICENSE` 同梱）。上流無改変コピー＋追加は `UPSTREAM.md` と `skill.yaml` のみ |

## 外部ソフトウェアへの依存（同梱はしていないが導入時に取得する）

| 場所 | 依存先 | ライセンス | 備考 |
|---|---|---|---|
| `tools-dist/local-search/` | SearXNG（検索基盤） | AGPL-3.0（上流リポジトリ表示） | `install.sh` が導入時に上流ソースを取得する。本リポジトリには設定ファイルと自前 wrapper のみ同梱し、SearXNG 本体は同梱しない。改変してネットワーク提供する場合は AGPL-3.0 の条件に従うこと |
| `tools-dist/local-search/` | trafilatura（本文抽出） | Apache-2.0（v1.8.0 以降。上流表示） | `install.sh` が pip で取得する。同梱しない |
| `tools-registry/` 記載の各種ツール | age / rtk / yt-dlp / cloudflared / uv / context-mode 等のバイナリ・パッケージ | 各上流ライセンスに従う（個別表示は**未確認**） | バイナリ自体は同梱せず、各環境で公式配布から取得する運用。取得元は各 `<name>.md` に記載 |
| `requirements.txt` | PyYAML / cryptography / requests | requests は Apache-2.0（上流表示）。他は各上流ライセンスに従う | 本体コードの Python 依存。同梱しない。requests は `tools/client_core.py` の HTTP transport（proxy 経由で urllib が大きい応答を切る環境向け。無ければ urllib へ縮退する任意依存だが、正式環境用に requirements へ入れる） |

## 自前と推定されるもの（出所記録なし）

| 場所 | 内容 | 状態 |
|---|---|---|
| `skills/` の残り 22 件 | 各種 skill（SKILL.md 中心、各 2〜3 ファイル） | 出所・ライセンス表示なし。自前作成と推定されるが、記録が無いため**未確認**。第三者由来が判明したものは上表へ移し、表示を追加する |
| `tools-dist/connectors/` | connector helper（40 本） | `README.md` に自前取り込みと記録あり。第三者由来の表示なし |
| `tools-dist/` の残り（agent-watch / agy-deliver / delegate-launch / heal-watch / hooks / local-search の自前分） | 自前スクリプト群 | 出所表示なし。自前と推定、**未確認** |
| `tools/` 本体ほか上記以外 | brainstitch 本体コード・文書 | 自前。Apache-2.0（本リポジトリの LICENSE） |

## 更新規律

- 第三者由来物を追加・更新したら、同じ変更で本表と同梱物の
  表示ファイル（LICENSE / UPSTREAM.md 等）を追随させる。
- 「未確認」のものは、来歴が確認できた時点で確定表記へ移す。
  確認できない間は未確認と明記したまま公開する。
