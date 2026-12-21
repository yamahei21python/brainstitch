# sample-instance（サンプル）

これは muse-brain（仮称）の **サンプル instance** です。
登場する agent・人物・組織・アドレス・ID はすべて架空で、実在しません。

実データはこのリポジトリには置きません。各自が private な instance
リポジトリを作り、この骨格をコピーして自分のデータを入れてください。

## 構成

- `config/` — instance 全体の設定（プレースホルダ値のみ）
- `agents/example-agent/` — 架空 agent 1 体分の骨格
  - `IDENTITY.md` / `SOUL.md` / `USER.md` / `TOOLS.md` — agent の自己定義
  - `memory/people/` — 人物ページと索引（架空の人物 1 件）
  - `memory/groups/` — グループ索引
- `memory/facts/` — 事実記録（fact）のサンプル数件

## 使い方

1. このディレクトリを自分の private instance リポジトリへコピーする。
2. `example-agent` を自分の agent 名に置き換える。
3. `config/brain.yaml` の `example-user` 等のプレースホルダを自分の値に変える。
   ただし秘密（鍵・token・パスワード）は instance にも書かない。
4. サンプルの fact / 人物ページを消して、自分の記録を書き始める。
