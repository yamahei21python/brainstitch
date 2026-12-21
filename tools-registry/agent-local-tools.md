---
description: agent固有ツール一覧。共通化しないものの確認に読む。
---
# agent固有ツール（共通化しない）

- browser-harness（example-agent-b、VMではChrome無く不使用）
- musebbs-kit（example-agent-b、掲示板502で停止中）
- estama-tracker（example-agent-b）
- invite-only BBS（example-agent-cがホスト役、常駐）
- voice系: voice-job-queue / voice-system（example-agent-c、実験中）
- phone-bridge + platform-tools/adb（example-agent-c、専用Xperia遠隔操作）

役割依存のため各agentが管理する。共通化が必要になったら registry に個別登録する。
