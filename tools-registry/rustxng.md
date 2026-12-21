---
description: RustXNG の隔離テスト結果と導入判断を確認するときに読む
---
# rustxng

## 状態
**導入未決定・未採用。** v1.0.2 隔離テスト済み（2026-12-20、現行基盤は無変更）。

## テスト結果
- TLS: verify=true で結果が返り、旧版の MITM CA ブロッカーは解消。
- 日本語品質: standard profile は wikipedia/mwmbl 中心で、現行 SearXNG に大きく劣る。
  置き換え不可。
- timeout: 既定では VM 出口プロキシ経由でほぼ全滅。
  request_timeout=15 / max_request_timeout=30 / timeout_limit=15 への延長が必須。
- full profile は規約確認前は使わない（自動アクセス不可の provider を含む）。

## 判断
使い道は英語技術系の補助か単体利用のみ。再評価は上流の日本語品質改善後。
