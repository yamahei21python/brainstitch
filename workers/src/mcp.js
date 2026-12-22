// MCP ラッパー: Streamable HTTP 上の JSON-RPC 2.0（素の fetch handler 用）。
// @cloudflare 系 SDK には依存しない。ステートレス運用のため、
// initialize / ping / tools/list / tools/call のみ実装し、
// 応答は単一 JSON（SSE ストリームは使わない）。
//
// deps: { getDesired(agent), reportStatus(payload), checkConformance(agent),
//         getStatusHistory(agent, limit) }

import { WORKER_VERSION } from "./version.js";
// 認証・権限確認は呼び出し側（router）が済ませ、auth を渡す。

export const MCP_TOOLS = [
  {
    name: "get_desired_state",
    description: "agent の desired state（schema:1）を取得する",
    inputSchema: {
      type: "object",
      properties: { agent: { type: "string" } },
      required: ["agent"],
    },
  },
  {
    name: "report_status",
    description: "status（hash とメタデータのみ）を報告する",
    inputSchema: {
      type: "object",
      properties: { status: { type: "object" } },
      required: ["status"],
    },
  },
  {
    name: "check_conformance",
    description: "desired と最新 status をサーバ側で照合し乖離を返す",
    inputSchema: {
      type: "object",
      properties: { agent: { type: "string" } },
      required: ["agent"],
    },
  },
  {
    name: "get_status_history",
    description: "agent の status 履歴（新しい順）を取得する",
    inputSchema: {
      type: "object",
      properties: {
        agent: { type: "string" },
        limit: { type: "integer", minimum: 1, maximum: 100 },
      },
      required: ["agent"],
    },
  },
];

const PROTOCOL_VERSION = "2025-03-26";

function rpcResult(id, result) {
  return { jsonrpc: "2.0", id, result };
}

function rpcError(id, code, message) {
  return { jsonrpc: "2.0", id, error: { code, message } };
}

function toolText(payload, isError = false) {
  return {
    content: [{ type: "text", text: JSON.stringify(payload) }],
    structuredContent: payload,
    isError,
  };
}

/**
 * JSON-RPC リクエスト 1 件を処理する。
 * 通知（id なし）は null を返す（HTTP 202 相当）。
 */
export async function handleMcpMessage(message, deps) {
  if (!message || typeof message !== "object" || message.jsonrpc !== "2.0"
      || typeof message.method !== "string") {
    return rpcError(message?.id ?? null, -32600, "invalid request");
  }
  const { id, method, params } = message;
  const isNotification = id === undefined || id === null;

  try {
    switch (method) {
      case "initialize":
        return rpcResult(id, {
          protocolVersion: params?.protocolVersion ?? PROTOCOL_VERSION,
          capabilities: { tools: {} },
          serverInfo: { name: "muse-brain-sync", version: WORKER_VERSION },
        });
      case "notifications/initialized":
      case "notifications/cancelled":
        return null;
      case "ping":
        return rpcResult(id, {});
      case "tools/list":
        return rpcResult(id, { tools: MCP_TOOLS });
      case "tools/call": {
        const name = params?.name;
        const args = params?.arguments ?? {};
        switch (name) {
          case "get_desired_state":
            return rpcResult(id, toolText(await deps.getDesired(args.agent)));
          case "report_status":
            return rpcResult(id, toolText(await deps.reportStatus(args.status)));
          case "check_conformance":
            return rpcResult(id, toolText(await deps.checkConformance(args.agent)));
          case "get_status_history":
            return rpcResult(id, toolText(
              await deps.getStatusHistory(args.agent, args.limit ?? 20)));
          default:
            return rpcError(id, -32602, `unknown tool: ${name}`);
        }
      }
      default:
        return isNotification ? null : rpcError(id, -32601, `method not found: ${method}`);
    }
  } catch (err) {
    // deps 側の業務エラー（権限・検証・未存在）は tool error として返す
    if (method === "tools/call") {
      return rpcResult(id, toolText({ error: String(err?.message ?? err) }, true));
    }
    return rpcError(id ?? null, -32603, String(err?.message ?? err));
  }
}
