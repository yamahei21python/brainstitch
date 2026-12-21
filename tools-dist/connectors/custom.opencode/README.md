# opencode delegation route — README

Muse（クラウドVM）から、ユーザーの Mac 上の opencode に作業を委任するための
経路一式の説明。接続仕様の正は `CONNECTOR.md`、委任手順の正はスキル
`opencode_delegation`。この文書は全体像・運用・障害対応をまとめる。

最終更新: 2026-10-26（構成完成・障害試験合格時点）

## なぜあるか

Muse の Mac アプリにはシェル実行機能がない（設計）。そこで
「VM＝司令塔、Mac＝ワーカー」の形で、Mac のローカルファイル・リポジトリ・
`gh` 等のローカルログインを Muse から使うために構築した。

## 構成

```
[Muse VM "muse" 100.75.29.51]            [Mac "mba" 100.77.167.84 / user kohei]
  エージェント・メモリ・監視                       │
        │  runtime proxy (:3130 に切替)          ├─ opencode serve :4096
        ├──── Tailscale (example-user21python.github) ┤    LaunchAgent ai.opencode.serve 管理
        │                                        ├─ sshd :22（鍵のみ・from= 制限）
        └──── watchdog hook（300秒間隔）          └─ tailscaled（Daemon + Agent）
```

| 部品 | 実体 |
|---|---|
| opencode serve | v1.19.4（`brew pin` 済み）。tailnet アドレスの 4096 番で待受、認証なし（後述） |
| LaunchAgent | `~/Library/LaunchAgents/ai.opencode.serve.plist`（ログイン時起動・KeepAlive、ログ `~/Library/Logs/opencode-serve*.log`） |
| 委任ヘルパー | `bin/opencode_api.py`（health / sessions / new / prompt / messages / abort） |
| SSH ラッパー | `~/workspace/bin/ssh-mba`＋ `~/workspace/bin/ssh-connect-proxy.py` |
| watchdog | hook `opencode-watchdog`（`~/hooks/scripts/opencode_watchdog.sh`＋`opencode_probe.py`、状態とログは `~/hooks/state/opencode-watchdog/`） |

## 使い方（Muse 側）

1. まず `opencode_api.py health` で生存と版を確認する。
2. セッションを作り、`prompt`（内部は `prompt_async`＋ポーリング）で投げる。
   同期版 `POST /session/:id/message` は使わない（タイムアウトする）。
3. GitHub の定型操作は Mac の `gh` 経由が標準。Muse のコネクタ書き込みは
   都度承認カードが出る（プラットフォーム仕様）ため例外扱い。
4. タスク文は自己完結に書く（Mac 側エージェントは会話文脈を見られない）。

## 監視と自動復旧

watchdog が 300 秒ごとに「実際のモデル完了」で意味的ヘルスチェックを行う
（`/global/health` の 200 だけでは不十分 — health が返るのにターンが進まない
故障が実在したため）。

```
probe 失敗 → SSH で launchctl kickstart -k gui/501/ai.opencode.serve
           → 20 秒待って再 probe
           → 成功: 静かに記録のみ（ユーザーに知らせない）
           → 失敗 / SSH 到達不能: 事故ごとに 1 回だけ、このチャットへ通知
```
再起動の最小間隔 15 分、多重実行ロックあり。

検証済みの障害試験（2026-10-26）:
- `launchctl kill TERM` → KeepAlive が新 PID で再起動、health 200
- `kill -STOP` で凍結 → watchdog が検出 → SSH kickstart → 再 probe OK
  （検出から復旧まで約 40 秒）、判定 silent「auto-repaired」

## 再起動・スリープ時の挙動

- **Mac 再起動**: FileVault ON のため、ユーザーがログインするまで全て停止
  （ここはユーザーしか解除できない）。ログイン後は tailscaled → serve の
  順に自動起動し、watchdog が正常を確認する。ユーザーの手作業は不要。
- **スリープ**: tailnet が切れ、Muse からは起こせない。現状 AC でも
  `sleep 1`（1分）設定 — `sudo pmset -c sleep 0`（AC時のみ無効化）が推奨。
- **serve の手動起動**（フォールバック）: 完全パス必須。
  `env -u OPENCODE_SERVER_PASSWORD /opt/homebrew/bin/opencode serve --hostname 100.77.167.84 --port 4096`

## セキュリティモデル

- serve は**パスワードなし**（ユーザーの明示的選択。opencode の basic-auth
  パスワードは Muse の Secure Vault に保持できない形式のため）。
  入口の防御は tailnet そのもの。tailnet 参加機器からは API に届く点を
  承知のうえで運用している。アクセス剥奪 = serve を止めること。
- SSH は鍵のみ・root 不可・`AllowUsers kohei`。ただし macOS の sshd は
  launchd の socket activation で、`ListenAddress` が効かず **:22 は全
  インターフェースで listen する**（LAN からポートは見える）。実効的な
  制御は authorized_keys の `from="100.75.29.51"` — Muse の鍵は VM
  （100.75.29.51）からのみ通る。ポート自体を隠すなら pf か Tailscale SSH
  （検討のうえ保留中）。

## 既知の落とし穴

- **版依存**: 1.18.31 は全モデル呼び出しが無限ハングした。`brew upgrade`
  の後は必ず serve を再起動する（旧プロセスは旧バイナリのまま動く）。
  版は pin 済み。
- **snapshot 事故（2026-10-25 の真因）**: `/Users/<user>` 自体が git repo
  のため、snapshot がホーム全体に `git add --all`（2.7GB の opencode.db・
  Library・キャッシュを含む）を毎ターン実行し、全ターンがモデル到達前に
  詰まった。対策として `~/.opencode/opencode.json` に `"snapshots": false`
  を**グローバル**設定中。このため undo/revert は全プロジェクトで無効。
  ホーム repo を整理するまで再有効化しないこと。
- **プロジェクト root の罠**: `.git` のないサブディレクトリ（例:
  kuchikomi）はプロジェクト root がホームに解決され、ホーム用
  インスタンスの不調をそのまま受ける。
- **rtk ラッパー**: Mac のシェルは `rtk` 経由で、`ls` の出力が握り
  潰される。委任コマンドでは `find` / `cat` / `du` / `ps` を使う。
- **proxy の作法**: tailnet 向けは proxy ポートを 3130 に読み替える。
  トークンはローテーションするので、proxy URL をファイルに保存しない
  （各ツールが実行時に環境変数から組み立てる）。
- **ssh の作法**: exec ユーザーは root で、素の `ssh` は `/root/.ssh` を
  読む。必ず `ssh-mba` ラッパー（鍵・known_hosts・ProxyCommand を明示）
  を使う。

## 既知の負債（優先順）

1. ホーム git repo の整理（272 件 dirty、2.7GB の opencode.db を内包）。
   snapshot 再有効化の前提。
2. `local.opencode.cleanup` LaunchAgent の無限ループ（現在 disabled、
   スクリプト本体は未修正。2026-10-25 に batches=12,607,379 / 5時間27分）。
3. usage_guard の `fetchOpenAIUsage()` に timeout なし（潜在バグ。
   OPENAI_ADMIN_KEY 設定時に API 停滞で固まる可能性。5 秒 timeout 推奨）。
4. 電源まわり: FileVault（再起動時はログイン必須）、AC スリープ 1 分、
   MacBook のバッテリー運用。構造的な答えは常時給電端末。

## 関連ファイル

- `CONNECTOR.md`（同ディレクトリ）— 接続仕様・運用ルールの正
- `~/workspace/custom-skills/opencode_delegation/SKILL.md` — 委任手順の正
- `~/hooks/scripts/opencode_watchdog.sh` / `opencode_probe.py` — 監視実装
- `~/workspace/bin/ssh-mba` — SSH ラッパー
