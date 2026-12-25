# App 側マージゲート（保護パス・承認条件）

`tools/gate.py` が PR の変更パス・レビュー・必須チェックから merge 可否を
決定論的に判定する。GitHub の branch protection / Ruleset に依存しない
代替ゲートであり、`tools/repo_sync.py` と `tools/human_pr.py` が同じ
`evaluate_merge()` を使う。

## 判定規則

1. **必須チェック**: `validate` チェック（`.github/workflows/validate-pr.yml`）
   が `success` であること。無い・失敗は merge 不可。
2. **保護パス**: 変更パスに次のいずれかを含む PR は、追加で人間の
   `APPROVED` レビューが必須。
   - `skills/**` `rules/**` `tools/**` `config/**` `.github/**`
   - `memory/approvals/**`
   - `ownership.yaml` `AGENTS.md`
3. 承認者 login は instance 側 `config/brain.yaml` の `human_login` と一致
   すること（レビューの `commit_id` が `head_sha` と異なる場合は無効）。
4. 保護パスを含まない PR（sync レーン）は必須チェックのみで merge 可。

`tools/gate.py` の `evaluate_merge()` は
`{mergeable, head_sha, protected_paths, human_login_configured, checks_ok,
approved, reasons}` を返す。秘密・token の値は読まない・出さない。

## 直接 push の事後監査

`tools/gate.py audit-direct --repo . --count 20` は `config/brain.yaml` に
`human_login` がある repo だけを監査対象にする（public 単体は対象外として
skipped を返す）。指定がある repo では main 履歴の直近 commit
から直接 push 疑い（マージコミット・squash merge（件名末尾 `(#<PR番号>)`）・
初期コミット・GitHub Actions bot の自動コミット以外）を抽出し、
疑いがあれば exit 1。件名末尾の PR 番号は偽装可能なため最終確認は
PR 紐付けで行う（#134）。`.github/workflows/validate-audit.yml`
が 6 時間毎に実行し、疑いがあれば Issue を起票する。

- ローカル git のみで判定する近似であり、PR 紐付けの最終確認は GitHub 側で行う。
- 保護パス PR の承認は human が行う。`tools/human_pr.py` は App 名義の
  review PR を作成し、承認・マージはしない。
