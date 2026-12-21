# Contributing

brainstitch への貢献ありがとうございます。まず以下を確認してください。

## ライセンスについて

本リポジトリは Apache-2.0 です（`LICENSE` 参照）。
貢献いただいた変更も Apache-2.0 で公開されます。大きな変更を送る前に、
Issue で方針を確認してください。

第三者由来の同梱物については [NOTICE.md](NOTICE.md) を参照してください。
それらには各上流のライセンスが適用されます。

## 変更の送り方

1. Issue で課題・提案を共有する（テンプレートあり）。
2. ブランチを切って変更し、Pull Request を出す（テンプレートの
   完了 / 未完了 / 理由、保護パス変更の明記、検証結果の記入が必須）。
3. PR 時 CI（`validate` チェック: 秘密スキャン + validate + tests）が
   通ること。

## 保護パス

以下のパスは保護パスです。変更を含む PR は、CI 通過に加えて
メンテナの承認（APPROVED レビュー）が必須です（詳細は `docs/gate.md`）。

- `skills/**` `rules/**` `tools/**` `config/**` `.github/**`
- `memory/approvals/**` `ownership.yaml` `AGENTS.md`

## 検証（ローカル）

```bash
python3 -m pip install -r requirements.txt
python3 tools/scan_secrets.py --repo .
python3 tools/validate.py --repo-only --repo .
python3 -m unittest discover -s tests
```

## 禁止事項

- 秘密・鍵・token の実値を、コード・文書・Issue・PR・コミットに書かない。
  参照名のみを書き、実値は各環境の安全な保管場所に置く。
- 個人名・実メールアドレス・実 ID 等の個人情報を新規に追加しない。
- 他者の著作物を同梱する場合は、出所とライセンス表示を
  [NOTICE.md](NOTICE.md) に追記し、上流のライセンス文を同梱する。

## セキュリティ報告

脆弱性は公開 Issue に書かず、[SECURITY.md](SECURITY.md) の手順で
報告してください。
