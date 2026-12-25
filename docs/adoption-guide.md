---
description: muse-brainの配布スクリプト・hook正本を各agentが導入するときに読む（コピペ手順と検証・報告形式）
---
# muse-brain 導入手順（各 agent 共通）

配布スクリプトは全 agent バイト同一。agent 固有値はスクリプトを手修正
せず、`agent.env`（repo 外・600）にだけ書く。hook の poll・slot時刻帯・
wakeプロンプト本文・報告条件の正本は `config/hooks.yaml` で、登録は
生成 JSON（`--emit-registration`）をそのまま使う。各自で組み立て直さない。

所要作業は下の 1〜7。終わったら 7 の形式で本人（と依頼元）へ報告する。

## 0-a. 新規 VM は provision を1回実行（推奨）

```bash
cd "$REPO"
python3 tools/provision_agent.py --repo "$REPO" --agent "$AGENT"   # plan（書込なし）
python3 tools/provision_agent.py --repo "$REPO" --agent "$AGENT" --apply \
  --calendar-repo <AI-activity-calendar の clone> \
  [--with local-search,delegate-launch]
```

- 1回で揃うもの（冪等・再実行可）: venv＋requirements / `agent.env`（非秘密キーのみ・既存値は上書きしない）/ 配布 hook スクリプト10本（script_sync と同一範囲）/ hook 登録 JSON（`~/hooks/state/registration.<agent>.json`）/ コアファイル同期（content-sync・symlink）/ decisions 投影 timer（AI-activity-calendar の installer を呼ぶ）
- 自動化しないもの（出力 `remaining` に出る）: App 鍵・token の配置（秘密は作成も出力もしない・存在チェックのみ）/ Muse の hook 登録（agent が `registration.<agent>.json` の `register: true` を適用）/ AI-activity-calendar の `config.json`（本人が配置）
- 任意: `--with local-search`（install.sh。要ネットワーク・root）、`--with delegate-launch`（`~/bin/delegate_launch.py` へ配置）
- 最後に `verify_adoption --full` 相当（core・timer 含む）を自動実行。出力は JSON（`steps` / `remaining` / `verify`）。`ok: false` は exit 1
- 前提: `python3`・`git`・Linux の systemd（timer 用）。OS パッケージの導入と sudo はしない（無ければ手順を表示）
- 秘密・個人設定・VM 固有値（OS ユーザー/実パス/proxy）は repo にも provision にも入れない（引数・`agent.env`・各 installer へ）

## 0. 前提・変数（手動で行う場合）

次の 1〜7 は provision が使う部品と同じ手順の手動版。provision を使った
場合は `remaining` の項目（App 鍵・hook 登録・timer config）だけ対応する。

自分の値を入れてから以降をコピペする。

```bash
AGENT=<example-agent|example-agent-b|example-agent-c の自分の名前>
REPO=<muse-brain clone のパス>          # 例: ~/workspace/muse-brain
PY=<venv の python>                     # 例: ~/muse-brain-venv/bin/python
HOOKS_DIR=~/hooks/scripts
ENV_FILE=~/.config/muse-brain/agent.env
```

- venv が無ければ作る: `python3 -m venv <venvパス>` の後
  `<venv>/bin/pip install pyyaml cryptography`
  （system python では curator/heal が落ちる）。
- 自 agent の GitHub App 鍵 `~/.config/muse-brain/app-<agent>.pem`（600）が
  あること。鍵の値は表示・送信しない。

## 1. pull（正本へ追随）

```bash
git -C "$REPO" status --short   # 未コミット変更があれば先に処理し、上書きしない
git -C "$REPO" pull --ff-only
git -C "$REPO" rev-parse --short HEAD
```

ff-only で失敗（分岐）したら止めて報告する。force 系は使わない。

## 2. agent.env 作成・更新

既存があれば不足キーだけ追記する（既存値を上書きしない。特にトークン類は
触らない）。必須キーは次の5つ。App ID / Installation ID は
`config/hosts.yaml` の**自 agent の行**の値を写す。

```bash
mkdir -p ~/.config/muse-brain && chmod 700 ~/.config/muse-brain
grep -A3 "agent: $AGENT" "$REPO/config/hosts.yaml"   # app_id / installation_id を確認
touch "$ENV_FILE" && chmod 600 "$ENV_FILE"
cat >> "$ENV_FILE" <<EOF
MUSE_BRAIN_AGENT=$AGENT
MUSE_BRAIN_REPO=$REPO
MUSE_BRAIN_PY=$PY
MUSE_BRAIN_APP_ID=<hosts.yaml の自agent行 app_id>
MUSE_BRAIN_INSTALLATION_ID=<hosts.yaml の自agent行 installation_id>
EOF
```

任意キー（既定でよければ不要）: `MUSE_BRAIN_WATCH_ISSUES`（既定 `10`）、
`MUSE_BRAIN_STATE_DIR`（既定 `~/hooks/state`）、
`MUSE_BRAIN_REPO_SLUG`（未設定時は `config/brain.yaml` から読む）、
`MUSE_BRAIN_SNAPSHOT_PY` / `MUSE_BRAIN_SNAPSHOT_LOG`、`MUSE_MAIL_BIN`。
雛形は `tools/agent.env.example`。`KEY=VALUE` 形式・1行1件・値に空白を
入れない（パスは `~/...` 形式可）。

## 3. スクリプト配置（バイト同一）

```bash
mkdir -p "$HOOKS_DIR"
cp "$REPO"/tools-dist/hooks/agent_env_loader.sh "$REPO"/tools-dist/hooks/muse-brain-*.sh "$REPO"/tools-dist/hooks/snapshot.py "$HOOKS_DIR"/
chmod +x "$HOOKS_DIR"/agent_env_loader.sh "$HOOKS_DIR"/muse-brain-*.sh
# 正本と一致するか（差分が出たら手修正が残っている。cp し直す）
for f in "$REPO"/tools-dist/hooks/agent_env_loader.sh "$REPO"/tools-dist/hooks/muse-brain-*.sh "$REPO"/tools-dist/hooks/snapshot.py; do
  cmp "$f" "$HOOKS_DIR/$(basename "$f")" || echo "DIFF: $(basename "$f")"
done
```

スクリプト冒頭への agent 名・パスの書き込みは禁止（旧方式）。値が
足りなければ hook が「設定不足」で wake するので、agent.env 側を直す。

## 4. hook 登録 JSON の適用

```bash
"$PY" "$REPO/tools/hooks_config.py" --repo "$REPO" \
  --emit-registration --agent "$AGENT" --out /tmp/muse-brain-registration.json
cat /tmp/muse-brain-registration.json
```

JSON の `register: true` の hook（heal / phase05-snapshot / night-sync /
issue-watch / heartbeat の5本）について、Muse の hooks 機能で次を行う。
既存登録がある場合は新規作成せず、内容が JSON と一致するか確認して
差分だけ更新する。

1. `hooks.list` で既存の `muse-brain-*` 登録を確認する。
2. 各 hook を登録・更新する: id は JSON の `id`、poll は
   `poll_interval_secs`、スクリプト本文は `$HOOKS_DIR/<script>` の
   ファイル内容そのまま、wake プロンプトは JSON の `wake_prompt`
   そのまま、delivery は自分の報告先チャット。
3. 新規 hook は disabled で作られる。`hooks.dry_run` で silent
   （issue-watch は mail 確認のみで silent）を確認してから
   `hooks.enable` する。「設定不足」で wake する場合は agent.env の
   必須キーを直して dry_run からやり直す。
4. night-sync の実行時刻帯は正本 slot（毎日 03:00-06:00 JST、失敗時
   同日再試行最大3回）どおりで、登録側で時刻指定はしない
   （poll 3600秒＋スクリプト内判定）。初回は基準記録のみでその日は
   実行されない（翌日 03:00 以降の最初の poll から通常運転）。
   導入直後に手動確認したい場合だけ
   `"$PY" "$REPO/tools/night_sync.py" --repo "$REPO" --agent "$AGENT" --force`
   を1回実行してよい（pull・heal・差分検知が実際に走る。差分が出たら
   wake プロンプトの手順で同期・報告する）。

## 5. curator ローカル hook の停止（中央実行）

curator は中央実行（`execution: central`）のためローカル登録しない。

1. `hooks.list` に `muse-brain-curator` があれば disable または削除する。
2. 停止したこと（元々無ければその旨）を報告に含める。
3. スクリプトファイル自体は残してよい（移行期・緊急手動用）。

## 6. 検証コマンド

```bash
"$PY" "$REPO/tools/hooks_config.py" --repo "$REPO" --check
"$PY" "$REPO/tools/verify_adoption.py" --repo "$REPO" --agent "$AGENT" \
  --env-file "$ENV_FILE" --hooks-dir "$HOOKS_DIR" \
  [--check-core] [--check-timer]   # 両方なら --full
```

- `verify_adoption.py` は agent.env 必須キー・権限、App ID と
  hosts.yaml の一致、配置スクリプトの hash 一致、生成物の正本一致を
  一括確認し、完了 / 未完了 / 理由で出す（秘密の値は出さない）。
- `--check-core` はコアファイル（固定パス）の同期状態、`--check-timer` は
  decisions 投影 timer（`ai-activity-project.timer`）も確認する。
  `--full` で両方。provision_agent は実行後に同じ確認を自動で行う。
- 「要手動確認」に出る hook 登録状態は `hooks.list` で目視確認する
  （local 5本 enabled・poll 正本どおり・curator 停止）。
  登録一覧 JSON を書き出せる環境では `--hooks-registry <path>` を付けると
  機械照合できる。
- 未完了が残る場合は解消して再実行する。解消できないものは理由と
  次の手を報告に書く。

## 7. 報告形式

次をそのまま埋めて本人へ報告する（依頼元 agent がいれば同じ内容を
Issue / メールでも返す）。

```text
muse-brain 導入報告（<agent名>）
完了:
- pull: HEAD <短縮sha>
- agent.env: 必須5キー設定済み（600）
- スクリプト配置: <本数>本、正本とバイト同一
- hook登録: local 5本 enabled（poll・wake_prompt は正本JSONどおり）、dry_run silent 確認済み
- curator: ローカル hook 停止済み（または元々未登録）
- 検証: hooks_config --check 0 error / verify_adoption 未完了なし
未完了:
- なし（あれば項目と理由）
理由:
- 未完了の理由と次の手（無ければ「なし」）
```

鍵・token・App ID の実値は報告に書かない。

## 付録: fixture で fresh 環境を検証する（初見確認用）

新規VM・初見向けの動作確認手順（`example-agent` のサンプル instance）。

```bash
# 1) 公開 repo の fresh clone から instance を作る（架空データのみ）
python3 tools/bootstrap.py --source . --target /tmp/sample-instance --init-git

# 2) provision を plan → apply（新規VMなので --apply。venv 作成と pip install は実実行）
python3 /tmp/sample-instance/tools/provision_agent.py \
  --repo /tmp/sample-instance --agent example-agent --apply \
  --venv /tmp/sample-instance-venv --skip-timer

# 3) 検証（core files も含める）
python3 /tmp/sample-instance/tools/verify_adoption.py \
  --repo /tmp/sample-instance --agent example-agent \
  --env-file ~/.config/muse-brain/agent.env \
  --hooks-dir ~/hooks/scripts --check-core
```

- 期待: provision の出力 JSON で `ok: true`、`verify.todo` が空、`steps` に error なし。
- `remaining` に出るものは自動作成しない（本物の環境では本人・agentが実施）:
  App 鍵（`~/.config/muse-brain/app-*.pem`）の配置、Muse hooks 登録
  （`~/hooks/state/registration.<agent>.json` の `register: true` を
  hooks 機能で適用。未登録は `verify_adoption` 上は「要手動確認」）。
- decisions 投影 timer は Linux の systemd 環境で `--calendar-repo
  <AI-activity-calendar の clone>` を付けて実行（`--skip-timer` を外す）。
  `~/.config/ai-activity-calendar/config.json`（個人設定）は事前に本人が配置。
