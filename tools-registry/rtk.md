---
description: rtk（シェル出力圧縮）の導入・検証手順。コマンド前置ルールの実体を確認するときに読む。
---
# rtk

- 版: 1.1.0 pin（2026-12-20 example-agent実測）。正本は bin/rtk、heal hookが /usr/local/bin/rtk へ復旧する。
- 用途: Mac由来指示のシェルコマンドに前置し、出力を圧縮してトークンを節約する。
- 検証: `~/workspace/bin/rtk --version` が 1.1.0。
- 入手元: バイナリ内文字列で github.com/rtk-ai/rtk を確認（2026-12-20）。
  16MBバイナリは git に入れない。配布経路案: (1) 各agentが公式releaseから
  v1.1.0 を取得し ~/workspace/bin/rtk へ配置、(2) 取得不可なら example-agent が
  muse-brain の GitHub Release asset として添付し他agentがDL（要本人承認）、
  (3) cargo build での再ビルドは Rust toolchain 前提で重いため最終手段。
