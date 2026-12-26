// Worker コード版の単一正本。health 応答・MCP serverInfo・
// workers/package.json の version はすべてここに一致させる
// （workers/test/router.test.js が一致を検証する）。
//
// 更新ルール: workers/src/ 配下を変更する PR では必ずここを bump する
// （互換を壊す変更・API 追加は minor、修正のみは patch）。
// bump しないと本番 /v1/health の version からデプロイ済みコードを
// 判別できない。デプロイ記録（tools/deploy_worker.py）と突き合わせて
// 「いつ・どの commit・どの version が本番か」を特定する
// （手順は workers/README.md「デプロイ状態の判別」）。
export const WORKER_VERSION = "0.3.0";
