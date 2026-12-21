---
description: 長時間実行・常駐・委託の見張り、課題ボード登録、固まり検出と復旧のときに読む。
---
# 見張り（watchdog）

- 課題ボードへの登録: ボードは agent-run-watch 登録済みの実行だけを表示する。
  Muse 単独作業が3ステップ以上または10分超見込みなら開始時に登録する:
  `~/workspace/bin/agent-watch.py register --engine muse --label "<日本語ラベル>"
  --progress <作業dir> --stall 3600 --deadline 7200 --session-ref "<chat/topic>"
  --context "<完了条件、本人待ちで止まりうる旨>" --workdir <dir>`、
  終わったターン内で `agent-watch.py done <id>`。pid は付けない。
  1ステップの回答・小さい修正は登録しない。
- 自動登録: opencode runner と Antigravity ラッパーは自分で登録・終了するので
  二重登録しない（AGENT_WATCH_ID がある場合はランチャーが所有、*_NO_REGISTER=1 で
  opt-out）。ブラウザ作業と汎用 subagent も runtime が記録するので手登録しない。
- agent-watch の状態: `status <id> <status>`
  （active/queued/wait_verify/wait_user/wait_reply/blocked/failed/done）、
  `fail <id>`、`update <id> --deadline <秒>`。委託が返って検収待ちなら done でなく
  wait_verify にし、検収合格で done、不合格で fail。監視対象は active のみ。
  done/failed は24h表示が残る。
- 棚の回収: shelf-inbox-watch の checker は curl＋リトライで取得し
  （urllib はプロキシで切断される）、3回連続失敗で「checker-blind」として起床する。
  hook `agy-orphan-watch`（300秒）が、active な登録に覆われていない20分超の
  非終端 interaction を走査して回収を促す。
- Antigravity の見張り: 登録は antigravity.py の call_stream 自体が行う。
  終了判定は実ステータスで行い（done は completed のみ、fail は終端エラー、
  非終端は active のまま期限延長）、stream 終了後は
  `agy.poll_final(id, timeout_s=...)` で終端までポーリングする（単発GETを信じない）。
  done/failed の watch_id を continue に再利用しない。
- 見張りの原則（opencode/cline 型）: 成果物・CPU で固まりを検出する。固まったら
  (1) 実行プロセスと常駐サービス／デーモンの両方を落とし、
  (2) 同じディレクトリ・同じセッションで再開、
  (3) 最終手段だけ別ディレクトリ＋新セッション（ファイルのみ引継ぎ）。
- 見張りの原則（Antigravity 型）: 後からの完了確認は実時間の固まり検出ではない。
  進捗（SSE／API のステップ）を見張り、固まったらローカル呼び出しを落として
  同じ interaction を `continue` で再開。新規実行は最終手段。
  「ローカルデーモンがない」は「見張り不要」ではない。
- 見張りの実装: hook `agent-run-watch`（120秒ポーリング、登録簿
  ~/hooks/state/agent-run-watch/runs.json）。委託のたびに登録し、完了で done にする。
  異常時のみ Muse が起きて上記の段階的復旧を行う。
