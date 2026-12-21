// REST + MCP のルーティング。store を注入するので node --test で検証できる。
//
//   GET  /v1/health                       公開
//   GET  /v1/desired?agent=X              要認証（自 agent or admin）
//   POST /v1/status                       要認証（payload.agent = 自 agent）
//   GET  /v1/status?agent=X&limit=N       要認証（自 agent or admin、agent 省略は admin のみ）
//   POST /v1/drift-proposal               要認証（自 agent or admin）
//   POST /mcp                             要認証（JSON-RPC: tools 4 種）
//
// 認証: agent 別 Bearer トークン。保存・照合は sha256 hash のみ。
// admin は env ADMIN_TOKEN_SHA256（secret、hash のみ）と照合する。

import { isAgentName, parseBearer, sha256Hex, timingSafeEqualHex } from "./auth.js";
import {
  MAX_STATUS_BYTES, checkConformance, validateDesired,
  validateDriftProposal, validateStatusPayload,
} from "./validate.js";
import { handleMcpMessage } from "./mcp.js";

export const API_VERSION = "0.1.0";

function json(status, payload) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

function clampLimit(raw, fallback = 20) {
  const n = Number.parseInt(raw ?? "", 10);
  if (!Number.isInteger(n) || n < 1) return fallback;
  return Math.min(n, 100);
}

export function createHandler({ store, adminTokenHash = null, now = () => new Date() }) {
  async function authenticate(request) {
    const token = parseBearer(request);
    if (!token) return null;
    const hash = await sha256Hex(token);
    if (adminTokenHash && timingSafeEqualHex(hash, adminTokenHash)) {
      return { role: "admin", agent: null };
    }
    const agent = await store.findAgentByTokenHash(hash);
    return agent ? { role: "agent", agent } : null;
  }

  function canAccess(auth, agent) {
    return auth.role === "admin" || auth.agent === agent;
  }

  async function readJson(request) {
    const text = await request.text();
    if (text.length > MAX_STATUS_BYTES) throw new HttpError(413, "payload too large");
    try {
      return JSON.parse(text);
    } catch {
      throw new HttpError(400, "invalid JSON");
    }
  }

  // --- 業務ロジック（REST / MCP 共通） ---

  async function getDesired(auth, agent) {
    if (!isAgentName(agent)) throw new HttpError(400, "agent invalid");
    if (!canAccess(auth, agent)) throw new HttpError(403, "forbidden");
    const desired = await store.getDesired(agent);
    if (!desired) throw new HttpError(404, "desired not found");
    const problem = validateDesired(desired);
    if (problem) throw new HttpError(500, `stored desired invalid: ${problem}`);
    return desired;
  }

  async function reportStatus(auth, payload) {
    const problem = validateStatusPayload(payload);
    if (problem) throw new HttpError(400, problem);
    if (!canAccess(auth, payload.agent)) throw new HttpError(403, "forbidden");
    const receivedAt = now().toISOString();
    const id = await store.insertStatus({
      agent: payload.agent,
      reported_at: payload.reported_at,
      received_at: receivedAt,
      desired_commit: payload.desired_commit,
      conformance: payload.conformance,
      payload,
    });
    await store.insertDriftEvents(id, payload.agent, receivedAt, payload.drifts ?? []);
    return { ok: true, id, agent: payload.agent, conformance: payload.conformance,
             received_at: receivedAt };
  }

  async function getStatusHistory(auth, agent, limit) {
    if (agent === null || agent === undefined) {
      if (auth.role !== "admin") throw new HttpError(403, "forbidden");
    } else {
      if (!isAgentName(agent)) throw new HttpError(400, "agent invalid");
      if (!canAccess(auth, agent)) throw new HttpError(403, "forbidden");
    }
    const rows = await store.listStatus(agent ?? null, clampLimit(limit));
    return {
      statuses: rows.map((r) => ({
        id: r.id, agent: r.agent, reported_at: r.reported_at,
        received_at: r.received_at, desired_commit: r.desired_commit,
        conformance: r.conformance, drifts: r.payload?.drifts ?? [],
      })),
    };
  }

  async function checkAgentConformance(auth, agent) {
    const desired = await getDesired(auth, agent);
    const latest = await store.latestStatus(agent);
    if (!latest) {
      return { agent, conformance: "unknown", drifts: [],
               desired_commit: desired.commit, status_id: null };
    }
    const result = checkConformance(desired, latest.payload?.measured);
    return { agent, ...result, desired_commit: desired.commit,
             status_desired_commit: latest.desired_commit, status_id: latest.id,
             received_at: latest.received_at };
  }

  async function createDriftProposal(auth, payload) {
    const problem = validateDriftProposal(payload);
    if (problem) throw new HttpError(400, problem);
    if (!canAccess(auth, payload.agent)) throw new HttpError(403, "forbidden");
    const id = await store.insertDriftProposal({
      agent: payload.agent,
      created_at: now().toISOString(),
      kind: payload.kind,
      target: payload.target,
      proposed_sha256: payload.proposed_sha256 ?? null,
      reason: payload.reason ?? null,
    });
    return { ok: true, id, state: "open" };
  }

  // --- HTTP ルーティング ---

  return async function handle(request) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    try {
      if (path === "/v1/health" && request.method === "GET") {
        return json(200, { ok: true, version: API_VERSION, time: now().toISOString() });
      }

      const known = ["/v1/desired", "/v1/status", "/v1/drift-proposal", "/mcp"];
      if (!known.includes(path)) return json(404, { error: "not found" });

      const auth = await authenticate(request);
      if (!auth) return json(401, { error: "unauthorized" });

      if (path === "/v1/desired") {
        if (request.method !== "GET") return json(405, { error: "method not allowed" });
        return json(200, await getDesired(auth, url.searchParams.get("agent")));
      }
      if (path === "/v1/status" && request.method === "POST") {
        return json(201, await reportStatus(auth, await readJson(request)));
      }
      if (path === "/v1/status" && request.method === "GET") {
        const agent = url.searchParams.get("agent");
        return json(200, await getStatusHistory(
          auth, agent, url.searchParams.get("limit")));
      }
      if (path === "/v1/drift-proposal") {
        if (request.method !== "POST") return json(405, { error: "method not allowed" });
        return json(201, await createDriftProposal(auth, await readJson(request)));
      }
      if (path === "/mcp") {
        if (request.method !== "POST") return json(405, { error: "method not allowed" });
        const message = await readJson(request);
        const deps = {
          getDesired: (agent) => getDesired(auth, agent),
          reportStatus: (status) => reportStatus(auth, status),
          checkConformance: (agent) => checkAgentConformance(auth, agent),
          getStatusHistory: (agent, limit) => getStatusHistory(auth, agent, limit),
        };
        const response = await handleMcpMessage(message, deps);
        if (response === null) return new Response(null, { status: 202 });
        return json(200, response);
      }
      return json(405, { error: "method not allowed" });
    } catch (err) {
      if (err instanceof HttpError) return json(err.status, { error: err.message });
      return json(500, { error: "internal error" });
    }
  };
}

export class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}
