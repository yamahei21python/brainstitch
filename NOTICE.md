# NOTICE（案）

> 状態: 棚卸し案（2026-12-21 実測）。本リポジトリ自体は Apache-2.0。以下は同梱・参照する
> 第三者由来物の出所とライセンス表示の有無を実測した一覧であり、
> 「不明」はリポジトリ内に表示が無く確認できなかったもの。
> 著作者名・上流 URL の正確な表記は各同梱物の表示ファイル
> （LICENSE / UPSTREAM.md / SKILL.md frontmatter）が正本。

## 同梱している第三者由来物（確認済み 3 件）

| 場所 | 物 | 出所の表示 | ライセンス表示 | 備考 |
|---|---|---|---|---|
| `tools-dist/last30days/`（214 ファイル） | last30days skill v5.1.0 | あり（`SKILL.md` frontmatter に上流リポジトリ URL・作者） | frontmatter に MIT と宣言。ライセンス文同梱済み（`LICENSE`） | ローカル改変は `LOCAL_NOTES.md` に記録。同梱済み |
| `skills/muse-xkit/`（23 ファイル） | muse-xkit | あり（`README.md` / `pyproject.toml` に上流リポジトリ URL） | **あり**（`LICENSE` 同梱、MIT） | ローカルルールは `LOCAL_NOTES.md` |
| `skills/imozuru/`（35 ファイル） | imozuru v2.3.3 | あり（`UPSTREAM.md` に上流 URL・導入 commit・導入日） | `UPSTREAM.md` に MIT と明記。ライセンス文同梱済み（`LICENSE`） | 上流無改変コピー＋追加は `UPSTREAM.md` と `skill.yaml` のみ。同梱済み |

## 外部ソフトウェアへの依存（同梱はしていないが導入時に取得する）

| 場所 | 依存先 | 出所・ライセンス表示 | 備考 |
|---|---|---|---|
| `tools-dist/local-search/` | SearXNG（検索基盤）、trafilatura（本文抽出） | **リポジトリ内に表示なし（不明）** | `install.sh` が導入時に上流ソースと pip パッケージを取得する。設定ファイルのみ同梱。公開前に上流ライセンスの確認と表示が必要 |
| `tools-registry/` 記載の各種ツール | age / rtk / yt-dlp / cloudflared / uv / context-mode 等のバイナリ・パッケージ | 各 `<name>.md` に取得元を記載。ライセンス表示は**未整備（不明）** | バイナリ自体は同梱せず、各環境で公式配布から取得する運用 |

## 自前と推定されるもの（出所記録なし）

| 場所 | 内容 | 状態 |
|---|---|---|
| `skills/` の残り 21 件 | 各種 skill（SKILL.md 中心、各 2〜3 ファイル） | 出所・ライセンス表示なし。自前作成と推定されるが、記録が無いため**未確認**。第三者由来のものが混ざっていないか、公開前に各 skill の来歴確認が必要 |
| `tools-dist/connectors/` | connector helper 31 件・40 本 | `README.md` に自前取り込みと記録あり。第三者由来の表示なし |
| `tools-dist/` の残り（agent-watch / agy-deliver / delegate-launch / heal-watch / hooks） | 自前スクリプト群 | 出所表示なし。自前と推定、**未確認** |
| `tools/` 本体 | brainstitch 本体コード | 自前。依存は [requirements.txt](requirements.txt)（PyYAML / cryptography、各上流ライセンスに従う） |

## 公開前に必要な作業（案）

1. last30days / imozuru: 上流のライセンス文（MIT）を取得して同梱する。
2. local-search: SearXNG / trafilatura のライセンスを確認し、本ファイルと
   `tools-dist/local-search/` 配下に表示を追加する。
3. `skills/` 残り 21 件と `tools-dist/` 自前推定分の来歴を確認し、
   第三者由来があれば本表へ移す。
4. 本リポジトリ自体のライセンス決定後、本ファイルを確定版にする。
