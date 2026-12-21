# config の役割

- `config/hooks.yaml` / `config/modes.yaml` — コードが読む共通正本。
  public リポジトリに含める。
- `config/brain.yaml` / `config/hosts.yaml` — private instance 側の設定。
  実値・実 ID は public に置かない。サンプルは
  `fixtures/sample-instance/config/` を参照。
- `config/skills.yaml` — agent ごとの設定は
  `agents/<agent>/config/skills.yaml` に置く。

fresh-clone から sample instance を作る場合は `tools/bootstrap.py` を使う。
