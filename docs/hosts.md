# host 棚卸し（config/hosts.yaml の解説）

- VM には `~/.agents/skills`・`~/.claude/skills` が無く、`.codex/skills` は `.system` のみ。
  存在しないパスへ symlink を作らない。`.system` は保持する。
- curator は Phase 0 同一 OS ユーザー開始（shared）。残留リスクは hosts.yaml に記録。
- 配布先パスの実在確認は Phase 0.5 で行う。
