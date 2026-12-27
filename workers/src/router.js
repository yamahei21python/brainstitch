// REST + MCP のルーティング。store を注入するので node --test で検証できる。
//
//   GET  /v1/health                       公開
//   GET  /v1/desired?agent=X              410 Gone（desired は deploy clone の
//                                         ローカル生成へ移行。既知ルートとして残す）
//   POST /v1/status                       要認証（payload.agent = 自 agent）
//   GET  /v1/status?agent=X&limit=N       要認証（自 agent or admin、agent 省略は admin のみ）
//   POST /v1/drift-proposal               要認証（自 agent or admin）
//   POST /mcp                             要認証（JSON-RPC: tools 2 種）
//   GET  /v1/admin/agents                 admin（登録 agent 一覧。hash は返さない）
//   POST /v1/admin/agents                 admin（token 発行・rotate。平文は応答で1回だけ）
//   DELETE /v1/admin/agents?agent=X       admin（無効化）
//   GET  /v1/admin/summary                admin（agent 別の最新 conformance 集計）
//   GET  /v1/admin/events?limit=N         admin（admin 操作の監査ログ）
//
// 認証: agent 別 Bearer トークン。保存・照合は sha256 hash のみ。
// admin は env ADMIN_TOKEN_SHA256（secret、hash のみ）と照合する。
// 非公開パス（未知パス含む）は認証前に IP 単位の試行制限をかける
// （未認証 flood で body 読込・hash・D1 を焼かない）。未知パスは
// 認証できた相手にだけ 404、それ以外は 401 を返す（列挙防止）。

import {
  hmacSha256Hex, isAgentName, parseBearer, sha256Hex, timingSafeEqualHex,
} from "./auth.js";
import {
  MAX_STATUS_BYTES, validateDriftProposal, validateStatusPayload,
} from "./validate.js";
import { handleMcpMessage } from "./mcp.js";
import { WORKER_VERSION } from "./version.js";

// 旧名。実体は version.js の WORKER_VERSION（単一正本）。
export const API_VERSION = WORKER_VERSION;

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

function clientIp(request) {
  const direct = request.headers.get("cf-connecting-ip");
  if (direct) return direct.trim();
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded) return forwarded.split(",")[0].trim();
  return "unknown";
}

export class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// D1 障害（行読み取り上限・一時障害等）は 500 ではなく 503 + 理由コードで返す。
// 内部エラー文・秘密は応答に出さない。IP レート制限の D1 失敗も既定で
// fail-closed（503 で止める）。
export class D1UnavailableError extends HttpError {
  constructor() {
    super(503, "d1_unavailable");
  }
}

function wrapStoreForD1(rawStore) {
  if (!rawStore || typeof rawStore !== "object") return rawStore;
  return new Proxy(rawStore, {
    get(target, prop) {
      const value = Reflect.get(target, prop, target);
      if (typeof value !== "function") return value;
      return async (...args) => {
        try {
          return await value.apply(target, args);
        } catch (err) {
          if (err instanceof HttpError) throw err;
          throw new D1UnavailableError();
        }
      };
    },
  });
}

export function createHandler({
  store: rawStore,
  adminTokenHash = null,
  now = () => new Date(),
  requireSignature = false,
  rateLimitPerMin = 60,
  ipRateLimitPerMin = 120,
  signatureWindowSec = 300,
}) {
  const store = wrapStoreForD1(rawStore);

  function desiredGone() {
    return json(410, {
      error: "desired endpoint removed; generate desired locally from the deploy clone",
    });
  }

  async function verifySignature(request, url, rawBody, token) {
    const tsHeader = request.headers.get("x-brain-timestamp");
    const nonce = request.headers.get("x-brain-nonce") || "";
    const sigHeader = request.headers.get("x-brain-signature") || "";
    if (!tsHeader || !/^\d+$/.test(tsHeader)) {
      throw new HttpError(401, "missing request timestamp");
    }
    if (!/^[A-Za-z0-9_-]{16,64}$/.test(nonce)) {
      throw new HttpError(401, "missing or invalid request nonce");
    }
    const ts = Number.parseInt(tsHeader, 10);
    const nowSec = Math.floor(now().getTime() / 1000);
    if (Math.abs(nowSec - ts) > signatureWindowSec) {
      throw new HttpError(401, "stale request timestamp");
    }
    const match = /^sha256=([0-9a-f]{64})$/.exec(sigHeader.trim());
    if (!match) throw new HttpError(401, "invalid signature");
    const message = `${ts}\n${nonce}\n${request.method}\n${url.pathname}${url.search}\n${rawBody}`;
    const expected = await hmacSha256Hex(token, message);
    if (!timingSafeEqualHex(expected, match[1])) {
      throw new HttpError(401, "invalid signature");
    }
    const fresh = await store.consumeNonce(nonce, nowSec, signatureWindowSec * 2);
    if (!fresh) throw new HttpError(401, "replayed request");
  }

  async function authenticate(request, url, rawBody) {
    const token = parseBearer(request);
    if (!token) return null;
    const hash = await sha256Hex(token);
    if (adminTokenHash && timingSafeEqualHex(hash, adminTokenHash)) {
      if (requireSignature) await verifySignature(request, url, rawBody, token);
      return { role: "admin", agent: null };
    }
    const agent = await store.findAgentByTokenHash(hash);
    if (!agent) return null;
    if (requireSignature) await verifySignature(request, url, rawBody, token);
    return { role: "agent", agent };
  }

  async function enforceRateLimit(auth) {
    if (auth.role !== "agent") return;
    const nowEpoch = Math.floor(now().getTime() / 1000);
    const ok = await store.consumeRateLimit(
      auth.agent, 60, rateLimitPerMin, nowEpoch);
    if (!ok) throw new HttpError(429, "rate limit exceeded");
  }

  async function enforceIpRateLimit(request) {
    if (typeof store.consumeRateLimit !== "function") return true;
    const nowEpoch = Math.floor(now().getTime() / 1000);
    // 未認証を含む全リクエストが対象。認証済み agent の識別とは別キーにする。
    return store.consumeRateLimit(
      `ip:${clientIp(request)}`, 60, ipRateLimitPerMin, nowEpoch);
  }

  function canAccess(auth, agent) {
    return auth.role === "admin" || auth.agent === agent;
  }

  async function readJson(rawBody) {
    try {
      return JSON.parse(rawBody);
    } catch {
      throw new HttpError(400, "invalid JSON");
    }
  }

  // --- 業務ロジック（REST / MCP 共通） ---

  async function reportStatus(auth, payload) {
    const problem = validateStatusPayload(payload);
    if (problem) throw new HttpError(400, problem);
    if (!canAccess(auth, payload.agent)) throw new HttpError(403, "forbidden");
    const receivedAt = now().toISOString();
    // desired は Workers に持たない（deploy clone のローカル生成が正本）。
    // クライアント申告の conformance / drifts / measured / core_hashes を
    // そのまま保存する（サーバ側の再照合は行わない）。
    const conformance = payload.conformance;
    const drifts = payload.drifts ?? [];
    const storedPayload = { ...payload, conformance, drifts };
    const id = await store.insertStatus({
      agent: payload.agent,
      reported_at: payload.reported_at,
      received_at: receivedAt,
      desired_commit: payload.desired_commit,
      conformance,
      payload: storedPayload,
    });
    await store.insertDriftEvents(id, payload.agent, receivedAt, drifts);
    if (store.touchAgentActivity) {
      await store.touchAgentActivity(payload.agent, receivedAt);
    }
    return { ok: true, id, agent: payload.agent, conformance,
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
        core_hashes: r.payload?.core_hashes ?? null,
      })),
    };
  }

  async function createDriftProposal(auth, payload) {
    const problem = validateDriftProposal(payload);
    if (problem) throw new HttpError(400, problem);
    if (!canAccess(auth, payload.agent)) throw new HttpError(403, "forbidden");
    const createdAt = now().toISOString();
    const id = await store.insertDriftProposal({
      agent: payload.agent,
      created_at: createdAt,
      kind: payload.kind,
      target: payload.target,
      proposed_sha256: payload.proposed_sha256 ?? null,
      reason: payload.reason ?? null,
    });
    if (store.touchAgentActivity) {
      await store.touchAgentActivity(payload.agent, createdAt);
    }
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

      const known = [
        "/v1/desired", "/v1/status", "/v1/drift-proposal", "/mcp",
        "/v1/admin/agents", "/v1/admin/summary", "/v1/admin/events",
      ];
      const bearer = parseBearer(request);

      // D1 を使わない判定（未知パス・desired 廃止）は D1 レート制限より先に返す。
      // 認証は通常どおり照合し、D1 障害時だけ D1 非依存の結論（404 / 410）へ
      // フォールバックする（未認証・不一致の 401 は通常どおり維持）。
      if (!known.includes(path)) {
        if (!bearer) return json(401, { error: "unauthorized" });
        let auth = null;
        try {
          auth = await authenticate(request, url, "");
        } catch (err) {
          if (err instanceof D1UnavailableError) {
            return json(404, { error: "not found" });
          }
          throw err;
        }
        if (!auth) return json(401, { error: "unauthorized" });
        return json(404, { error: "not found" });
      }
      if (path === "/v1/desired" && request.method === "GET") {
        if (!bearer) return json(401, { error: "unauthorized" });
        let auth = null;
        try {
          auth = await authenticate(request, url, "");
        } catch (err) {
          if (err instanceof D1UnavailableError) return desiredGone();
          throw err;
        }
        if (!auth) return json(401, { error: "unauthorized" });
        return desiredGone();
      }

      // 非公開パス（未知パス含む）は body 読込・hash・D1 の前に IP 単位で制限。
      // D1 障害時は fail-closed（503 d1_unavailable）。
      if (!(await enforceIpRateLimit(request))) {
        return json(429, { error: "rate limit exceeded" });
      }
      // トークンが無いリクエストは body を読まずに 401。
      if (!bearer) return json(401, { error: "unauthorized" });

      let rawBody = "";
      if (request.method !== "GET" && request.method !== "HEAD") {
        rawBody = await request.text();
        if (rawBody.length > MAX_STATUS_BYTES) {
          return json(413, { error: "payload too large" });
        }
      }

      const auth = await authenticate(request, url, rawBody);
      if (!auth) return json(401, { error: "unauthorized" });
      // 書き込み系に加え、GET の desired/status も agent 単位で制限する
      // （admin は enforceRateLimit 内で免除。health は公開のため対象外）。
      if (request.method === "POST" || request.method === "DELETE"
          || (request.method === "GET"
              && (path === "/v1/desired" || path === "/v1/status"))) {
        await enforceRateLimit(auth);
      }

      if (path === "/v1/admin/agents") {
        if (auth.role !== "admin") return json(403, { error: "forbidden" });
        if (request.method === "GET") {
          return json(200, { agents: await store.listAgents() });
        }
        if (request.method === "POST") {
          const payload = await readJson(rawBody);
          if (!isAgentName(payload?.agent)) {
            throw new HttpError(400, "agent invalid");
          }
          const token = randomToken();
          const createdAt = now().toISOString();
          await store.upsertAgent(payload.agent, await sha256Hex(token), createdAt);
          if (store.insertAdminEvent) {
            await store.insertAdminEvent(
              "token_issue_or_rotate", "admin", payload.agent, createdAt);
          }
          // 平文トークンはこの応答でのみ返す（保存・ログ出力しない）。
          return json(201, {
            ok: true, agent: payload.agent, token, created_at: createdAt,
          });
        }
        if (request.method === "DELETE") {
          const agent = url.searchParams.get("agent");
          if (!isAgentName(agent)) throw new HttpError(400, "agent invalid");
          const done = await store.disableAgent(agent);
          if (!done) throw new HttpError(404, "agent not found");
          if (store.insertAdminEvent) {
            await store.insertAdminEvent(
              "token_disable", "admin", agent, now().toISOString());
          }
          return json(200, { ok: true, agent, disabled: true });
        }
        return json(405, { error: "method not allowed" });
      }

      if (path === "/v1/admin/summary") {
        if (request.method !== "GET") {
          return json(405, { error: "method not allowed" });
        }
        if (auth.role !== "admin") return json(403, { error: "forbidden" });
        const nowSec = Math.floor(now().getTime() / 1000);
        if (store.pruneRateLimits) {
          await store.pruneRateLimits(nowSec - 3600);
        }
        if (store.pruneNonces) await store.pruneNonces(nowSec);
        const agents = await store.listAgents();
        const rows = [];
        for (const a of agents) {
          const latest = await store.latestStatus(a.agent);
          rows.push({
            agent: a.agent,
            disabled: Boolean(a.disabled),
            created_at: a.created_at,
            desired_commit: latest?.desired_commit ?? null,
            conformance: latest?.conformance ?? "unknown",
            reported_at: latest?.reported_at ?? null,
            received_at: latest?.received_at ?? null,
            drift_count: latest?.payload?.drifts?.length ?? 0,
            core_hashes: latest?.payload?.core_hashes ?? null,
            last_used_at: a.last_used_at ?? null,
          });
        }
        return json(200, { agents: rows });
      }

      if (path === "/v1/admin/events") {
        if (request.method !== "GET") {
          return json(405, { error: "method not allowed" });
        }
        if (auth.role !== "admin") return json(403, { error: "forbidden" });
        const limit = clampLimit(url.searchParams.get("limit"), 50);
        return json(200, { events: await store.listAdminEvents(limit) });
      }

      if (path === "/v1/desired") {
        if (request.method !== "GET") return json(405, { error: "method not allowed" });
        // desired 取得 API は廃止（deploy clone のローカル生成へ移行）。
        // 旧クライアントが失敗を観測できるよう 410 Gone を返す。
        return desiredGone();
      }
      if (path === "/v1/status" && request.method === "POST") {
        return json(201, await reportStatus(auth, await readJson(rawBody)));
      }
      if (path === "/v1/status" && request.method === "GET") {
        const agent = url.searchParams.get("agent");
        return json(200, await getStatusHistory(
          auth, agent, url.searchParams.get("limit")));
      }
      if (path === "/v1/drift-proposal") {
        if (request.method !== "POST") return json(405, { error: "method not allowed" });
        return json(201, await createDriftProposal(auth, await readJson(rawBody)));
      }
      if (path === "/mcp") {
        if (request.method !== "POST") return json(405, { error: "method not allowed" });
        const message = await readJson(rawBody);
        const deps = {
          reportStatus: (status) => reportStatus(auth, status),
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

function randomToken() {
  const bytes = new Uint8Array(32);
  crypto.getRandomValues(bytes);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
