# config の役割

- `config/hooks.yaml` / `config/modes.yaml` — コードが読む共通正本。
  public リポジトリに含める。
- `config/brain.yaml` / `config/hosts.yaml` — private instance 側の設定。
  実値・実 ID は public に置かない。サンプルは
  `fixtures/sample-instance/config/` を参照。
- `config/code-import-excludes.txt` — private instance 側の設定。
  `tools/import_code.py` が既定で読む取り込み除外 glob（1行1glob）。
  instance 側で先行改変したコードの巻き戻し防止用。サンプルは
  `fixtures/sample-instance/config/` を参照。
- `config/skills.yaml` — agent ごとの設定は
  `agents/<agent>/config/skills.yaml` に置く。

fresh-clone から sample instance を作る場合は `tools/bootstrap.py` を使う。
