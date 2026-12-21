---
description: 作業を委託するとき、委託先・入口・検証の段階を選ぶときに読む。
---
# 委託（delegation）

- 入口は runner `~/workspace/opencode-runner/run.py --agent <name>`
  （Gemini Lite / Zro レーン振り分け）。Zen（~/workspace/bin/opencode-zen.py）は緊急時のみ。
  全体図: ~/workspace/opencode-delegation/ROUTING_RULES.md、監視は goal opencode-1。
- サイズ閾値: 読む量・書く量が大きいときだけ委託する。小さい一手間と、
  自分が全文読み直すことになる仕事は直接やる。
- ステップ数ルール: 開始前に見積を述べる。<10 は Muse 直接、≥10 は聞かずに
  Antigravity へ委託。発見型（調査・監査・深掘り）はステップ数によらず
  Antigravity 先行＋Muse が事実確認と検収。>30 は分割してから委託。
  設計・判断・セキュリティ設計・検収は Muse に残す。
- 検証の段階: 軽い検証で可 = 構造化抽出・形式変換、範囲を区切ったファイル整理
  （結果ツリーを確認）、コードベースQ&A（実ファイルでスポットチェック）、
  形式の厳密な小さい生成。全検証が必須 = コーディング（diff 確認＋テスト再実行、
  自分で。自己申告のテスト結果を信じない）、長文要約（主要な数値・固有名詞は
  原文と全件突合）、翻訳・文章ドラフト（曜日やニュアンスは Muse が確認）、
  Web取得＋要約／ファイル化（鮮度と正しさは Muse が確認）。
- 委託しない: 判断と優先順位、本人の私的文脈が要る仕事、対外アクション
  （送信・予約・支払い）、最終検証そのもの。
- 運用: 委託は1回を小さく（分単位、開きっぱなしにしない）。ラッパーがエラー
  （Mac スリープ／枠上限）なら聞かずに自分でやる。small_refactor のレビュー
  副呼び出しは一時的に失敗しうる（ECONNRESET）— 委託結果を「レビュー済み」と
  その申告だけで扱わない。
- 起動確認（必須）: 長い委託・バックグラウンド実行は必ず
  `~/workspace/bin/delegate_launch.py --log <log> --grace 25 -- <cmd...>` 経由で
  起動し、alive 判定（または同等の生存＋ログ新鮮さの明示確認）を同じターンで
  得てから「実行中」と報告する。起動受付だけで実行中と言わない。状態を聞かれた
  ときも、生存とログ末尾を先に確認してから答える。dead 判定は末尾と一緒に即報告する。
- opencode.jsonc の残骸: ラッパー生成ファイル（マーカー行あり、または旧形式で
  apiKey が `hsurr:` で始まる単独 provider）かつ所有プロセスが生きていない場合だけ
  自動削除される。それ以外（実稼働中・本人の設定）は触らない。
- runner の `--continue` は同じ cwd の前セッションを再開する。再試行・完了ラウンドは
  fresh でなく `--continue` を使う。fresh は新規チケットか、前セッションの方向自体が
  問題のときだけ。
- rtk: Mac 由来の指示はシェルコマンドに `rtk` を前置する。実体は VM の
  /usr/local/bin/rtk（正本 ~/workspace/bin/rtk、heal hook が復旧）。
- 委託ログ: opencode 委託のたびに ~/workspace/opencode-delegation/DELEGATION_LOG.md
  へ1件追記（日付・分類・結果・検証方法・教訓、秘密なし）。原文は90日保持後に要約。
  20件たまるか月次で見直し、ルール改定を本人に提案する。
- 委託ビルドの分担: Muse は仕様書を1本書いて丸ごと渡す（目的と前提、正準と
  触ってよい範囲、成果物ツリーと依存制限、保存先とレコード形、エンドポイント／
  関数ごとの契約、認証の詳細—実値でなく env 名とダミー、外部サービスのアダプタ
  境界とテスト用 fake、必須テストケース列挙、引継ぎ形式）。Muse が持つ: 仕様作成、
  セキュリティ設計、実インフラと資格情報の用意、デプロイ、検収。委託先が持つ:
  仕様内の実装選択。仕様が黙っている点は聞かずに最も単純な選択を取り、逸脱を
  notes に記録する。自分のテスト全合格が引継ぎ条件。
- 委託 brief は commission-brief スキルで書く・直す・送信前確認する。
- Antigravity への引継ぎは brief 末尾に agy-deliver の PROTOCOL_BLOCK
  （~/workspace/agy-deliver/PROTOCOL_BLOCK.md）を逐語で貼る。成果物は outbox/ の
  MANIFEST.json＋DELIVERY で受け取り、
  `python3 ~/workspace/agy-deliver/agy_get.py --state <state> --out <dir>` で
  sha256 検証して回収する。
- kaggleAI テスト環境: venv は ~/workspace/ptest-venv。実行は
  ~/workspace/bin/run-kaggleai-tests.sh。フルスイート基準は 355 passed / 0 failed。
