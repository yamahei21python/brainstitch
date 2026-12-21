---
description: muse-xkit（X読み取り）の前提と制約を確認するときに読む
---
# muse-xkit

## 何か
X（Twitter）をAPIキー・cookieなしで読む skill。実体は skill 配布で入るため
追加導入はない。skill 本体は skills/muse-xkit が正本（3agent同一）。

## 前提
- local-search（SearXNG経由の検索）と Exa 等の公開チャネルを使う。
- Xへのログインは禁止。検索は Apify 経由のみ、というローカルルールが
  LOCAL_NOTES.md にあり、正本より優先する。

## 検証
SKILL.md が存在し、公開投稿1件が読めること。
