# email 方針（確定済み）

- secret 分類は実施済みで実値 0 件（2026-12-20）。
- 専用アカウントのメールアドレスはそのまま repo に入れる（本人決定 2026-12-20）。
- validate の email 走査は PII フィールド（fact/inbox excerpt、entity summary/本文、
  topic 本文、cold archive）を対象とし、CONNECTOR.md・skills・docs の既存 email は
  例外リストで管理する（DESIGN §5.7）。
- 個人アカウントのアドレス1件の扱いは未決（REQUIREMENTS §8 参照）。Phase 1 取込時に確定する。
