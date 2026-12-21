# 時刻・hash 規則（DESIGN §3.1）

- 全 timestamp は UTC ISO8601（`Z` 必須）。`date` は UTC 日付 `YYYY-MM-DD`。
- `valid_until` は UTC timestamp 推奨。date のみの場合はその日 UTC 23:59:59Z 終端として比較する。
- 並び順・失効判定は TZ に依存しない（UTC 固定 comparator）。

## excerpt_sha256

原文抜粋（redact 前）→ NFC 正規化 → 連続空白を半角空白1個に畳む → 前後トリム →
UTF-8 バイト列 → SHA-256 hex。

テストベクタ:

| 入力 | 正規化後 | SHA-256 |
|---|---|---|
| `hello  world` | `hello world` | `b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9` |
| `  朝型  です ` | `朝型 です` | （tools/brain_common.py の excerpt_sha256 で再現） |
