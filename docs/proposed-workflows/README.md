# 提案workflow（App権限不足のため未配置）

GitHub Appに workflows 権限が無く push できないため、`.github/workflows/` へ配置すべきファイルをここに置く。配置は workflows 権限を持つ者（MacMuse/本人）が行う。

- curator.yml: 既存 curator-fallback の置換（#48 本番化）
- validate-pr.yml: 新規 PR CI（#68）
