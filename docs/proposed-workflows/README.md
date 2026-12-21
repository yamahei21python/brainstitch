# 提案 workflow（役目終了）

`.github/workflows/curator.yml` と `.github/workflows/validate-pr.yml` は
配置済みのため、このディレクトリは履歴としてのみ残す。新しい workflow は
直接 `.github/workflows/` に置く。

- curator.yml: 中央実行（本番）— `.github/workflows/curator.yml`
- validate-pr.yml: PR 時 CI — `.github/workflows/validate-pr.yml`
