# 人間承認ファイルの運用（DESIGN §3.4/§5.9）

- `memory/approvals/<ULID>.yaml` は human のみ書き込む（保護パス）。
- 追加・削除・差し替えは `tools/human_pr.py` で App 名義 review PR を作成し、
  human が CODEOWNERS として approve・マージする。
  GitHub Web で human 名義の保護パス PR を直接開かない（自己承認できない）。
- `subject_refs` は1〜100件。週次 tentative 確認は1ファイル1PRに束ねる。
- kind: `user_confirmation` / `pii_approval` / `deprecate_approval`。
