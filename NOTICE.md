# NOTICE

本リポジトリ自体は Apache License 2.0（[LICENSE](LICENSE)）。
以下は同梱・参照する第三者由来物の出所とライセンス表示の一覧
（2026-12-22 実測で確定）。著作者名・上流 URL の正確な表記は
各同梱物の表示ファイル（LICENSE / UPSTREAM.md / SKILL.md
frontmatter）が正本であり、本ファイルはその索引である。
機械可読のライセンス欄は各 `skills/<name>/skill.yaml` の `license` と
`tools-dist/COMPONENTS.yaml` で、`tools/validate.py` が欠落を error にする。
「未確認」はリポジトリ内に表示が無く、来歴を確認できなかったもの。

## 同梱している第三者由来物（確認済み 3 件）

| 場所 | 物 | 出所の表示 | ライセンス |
|---|---|---|---|
| `skills/last30days/`（214 ファイル） | last30days skill v5.1.2 | `SKILL.md` frontmatter に上流リポジトリ URL・作者 | MIT（frontmatter 宣言、ライセンス文 `LICENSE` 同梱）。ローカル改変は `LOCAL_NOTES.md` に記録 |
| `skills/muse-xkit/`（24 ファイル） | muse-xkit v3.0.1 | `README.md` / `pyproject.toml` に上流リポジトリ URL | MIT（`LICENSE` 同梱）。ローカルルールは `LOCAL_NOTES.md` |
| `skills/imozuru/`（36 ファイル） | imozuru v2.3.3 | `UPSTREAM.md` に上流 URL・導入 commit・導入日 | MIT（`UPSTREAM.md` 明記、ライセンス文 `LICENSE` 同梱）。上流無改変コピー＋追加は `UPSTREAM.md` と `skill.yaml` のみ |

## 外部ソフトウェアへの依存（同梱はしていないが導入時に取得する）

| 場所 | 依存先 | ライセンス | 備考 |
|---|---|---|---|
| `tools-dist/local-search/` | SearXNG（検索基盤） | AGPL-3.0（上流リポジトリ表示） | `install.sh` が導入時に上流ソースを取得する。本リポジトリには設定ファイルと自前 wrapper のみ同梱し、SearXNG 本体は同梱しない。改変してネットワーク提供する場合は AGPL-3.0 の条件に従うこと |
| `tools-dist/local-search/` | trafilatura（本文抽出） | Apache-2.0（v1.8.0 以降。上流表示） | `install.sh` が pip で取得する。同梱しない |
| `tools-registry/` 記載の各種ツール | age / rtk / yt-dlp / cloudflared / uv / context-mode 等のバイナリ・パッケージ | 各上流ライセンスに従う（個別表示は**未確認**） | バイナリ自体は同梱せず、各環境で公式配布から取得する運用。取得元は各 `<name>.md` に記載 |
| `requirements.txt` | PyYAML / cryptography / requests | requests は Apache-2.0（上流表示）。他は各上流ライセンスに従う | 本体コードの Python 依存。同梱しない。requests は `tools/client_core.py` の HTTP transport（proxy 経由で urllib が大きい応答を切る環境向け。無ければ urllib へ縮退する任意依存だが、正式環境用に requirements へ入れる） |

## 自前のもの（2026-12-26 確認・Apache-2.0）

リポジトリ内に上流 URL・第三者ライセンス表示が無く、内容も Muse 運用固有の
ものは自前（本リポジトリの Apache-2.0 に従う）と確定した。機械可読の
ライセンス欄は `skills/<name>/skill.yaml` の `license`（第三者物は `origin` も）
と `tools-dist/COMPONENTS.yaml` に置き、`tools/validate.py` が欠落を error にする。

| 場所 | 内容 | ライセンス |
|---|---|---|
| `skills/` の残り 22 件（agent_liaison_email, amazon_research, ambiguous_question_disambiguation, business_trip_itinerary, claim_source_verification, commission-brief, context-mode-logs, cron_creation_policy, dedicated_account_registration, delegated_acceptance_verification, free_tier_quota_budgeting, live_status_verification, load_trim_checklist, local_transit_in_trip, mens_esthe_previsit_research, notebooklm_auth_recovery, opencode_delegation, paste_ready_agent_handoff, pi_opencode_delegation, resumable_save_design, timetable_first_local_transit, yodobashi_purchase） | Muse 内製 skill（SKILL.md 中心） | Apache-2.0（ルート `LICENSE`）。`skill.yaml` に `license: Apache-2.0` |
| `tools-dist/` の各コンポーネント（agent-watch / agy-deliver / connectors 40 本 / delegate-launch / heal-watch / hooks / local-search の自前分） | `tools-dist/COMPONENTS.yaml` が台帳。connectors は `README.md` に example-agent 環境から自前取り込みの記録 | Apache-2.0（ルート `LICENSE`） |
| `tools/` 本体ほか上記以外 | brainstitch 本体コード・文書 | Apache-2.0 |

## 更新規律

- 第三者由来物を追加・更新したら、同じ変更で本表と同梱物の
  表示ファイル（LICENSE / UPSTREAM.md 等）を追随させる。
- skill を追加したら `skill.yaml` に `license` を書く（第三者物は `origin` も）。
  tools-dist にコンポーネントを追加したら `tools-dist/COMPONENTS.yaml` に
  `path` と `license` を書く。どちらも欠落は `tools/validate.py` が error にする。
  `license` が Apache-2.0 でない skill は `origin` 必須で、本ファイルへの
  `skills/<name>/` 記載も必須（欠落は同じく error）。
- 「未確認」のものは、来歴が確認できた時点で確定表記へ移す。
  確認できない間は未確認と明記したまま公開する。
