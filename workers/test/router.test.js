// Workers API のテスト（node --test、外部依存なし）。
// store はインメモリ実装を注入し、REST / MCP / 認証 / 検証を検証する。

import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash, createHmac } from "node:crypto";

import { readFileSync } from "node:fs";

import { API_VERSION, createHandler } from "../src/router.js";
import { WORKER_VERSION } from "../src/version.js";
import { createMemoryStore } from "../src/store-memory.js";
import { sha256Hex, timingSafeEqualHex } from "../src/auth.js";
import {
  validateDriftProposal, validateStatusPayload,
} from "../src/validate.js";

const sha = (text) => createHash("sha256").update(text).digest("hex");

function conformingStatus(overrides = {}) {
  return {
    schema: 1,
    agent: "TestMuse",
    reported_at: "2026-12-21T00:01:00Z",
    desired_commit: "abc1234",
    conformance: "ok",
    drifts: [],
    measured: {
      scripts: [{ path: "tool.sh", exists: true, sha256: sha("tool v1") }],
      core_files: [{ key: "AGENTS.md", exists: true, sha256: sha("agents") }],
      hooks: [{
        id: "muse-brain-heal", script_exists: true,
        script_sha256: sha("heal"), registered: true, poll_sec: 300, enabled: true,
      }],
    },
    ...overrides,
  };
}

async function setup() {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token"), OtherMuse: sha("other-token") },
  });
  const handler = createHandler({
    store,
    adminTokenHash: sha("admin-token"),
    now: () => new Date("2026-12-21T00:02:00Z"),
  });
  return { store, handler };
}

function req(path, { method = "GET", token, body, headers = {} } = {}) {
  return new Request(`https://sync.example${path}`, {
    method,
    headers: {
      ...headers,
      ...(token ? { authorization: `Bearer ${token}` } : {}),
      ...(body !== undefined ? { "content-type": "application/json" } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

test("auth helpers: sha256 and timing-safe compare", async () => {
  assert.equal(await sha256Hex("agent-token"), sha("agent-token"));
  assert.equal(timingSafeEqualHex(sha("a"), sha("a")), true);
  assert.equal(timingSafeEqualHex(sha("a"), sha("b")), false);
  assert.equal(timingSafeEqualHex(sha("a"), "short"), false);
});

test("health is public, everything else requires auth", async () => {
  const { handler } = await setup();
  const health = await handler(req("/v1/health"));
  assert.equal(health.status, 200);
  const healthBody = await health.json();
  assert.equal(healthBody.ok, true);
  // health の version は version.js の単一正本と一致する（デプロイ判別用）
  assert.equal(healthBody.version, WORKER_VERSION);
  assert.match(WORKER_VERSION, /^\d+\.\d+\.\d+$/);
  assert.equal(API_VERSION, WORKER_VERSION);
  // package.json の version も正本に一致させる（bump 漏れ検出）
  const pkg = JSON.parse(readFileSync(
    new URL("../package.json", import.meta.url), "utf-8"));
  assert.equal(pkg.version, WORKER_VERSION);

  assert.equal((await handler(req("/v1/desired?agent=TestMuse"))).status, 401);
  assert.equal(
    (await handler(req("/v1/desired?agent=TestMuse", { token: "wrong" }))).status,
    401,
  );
  assert.equal((await handler(req("/nope", { token: "agent-token" }))).status, 404);
});

test("GET /v1/desired is gone (410) for authenticated callers", async () => {
  const { handler } = await setup();
  const own = await handler(req("/v1/desired?agent=TestMuse", { token: "agent-token" }));
  assert.equal(own.status, 410);
  assert.match((await own.json()).error, /desired endpoint removed/);
  const admin = await handler(req("/v1/desired?agent=TestMuse", { token: "admin-token" }));
  assert.equal(admin.status, 410);
  const post = await handler(req("/v1/desired", {
    method: "POST", token: "agent-token", body: {},
  }));
  assert.equal(post.status, 405);
});

test("POST /v1/status stores report and drift events", async () => {
  const { store, handler } = await setup();
  const drifted = conformingStatus({
    conformance: "drift",
    drifts: [{
      kind: "script", target: "tool.sh", reason: "hash_mismatch",
      expected_sha256: sha("tool v1"), actual_sha256: sha("tampered"),
    }],
  });
  drifted.measured.scripts[0].sha256 = sha("tampered");

  const res = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: drifted,
  }));
  assert.equal(res.status, 201);
  const body = await res.json();
  assert.equal(body.conformance, "drift");
  assert.equal(store._statuses.length, 1);
  assert.equal(store._driftEvents.length, 1);
  assert.equal(store._driftEvents[0].target, "tool.sh");

  // 他 agent 名義の報告は拒否
  const forged = await handler(req("/v1/status", {
    method: "POST", token: "other-token", body: conformingStatus(),
  }));
  assert.equal(forged.status, 403);
});

test("status payload with body content is rejected", async () => {
  const { handler } = await setup();
  const withBody = conformingStatus();
  withBody.measured.scripts[0].body = "file contents here";
  assert.match(validateStatusPayload(withBody), /forbidden key/);

  const res = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: withBody,
  }));
  assert.equal(res.status, 400);
});

test("GET /v1/status history and admin overview", async () => {
  const { handler } = await setup();
  await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  const history = await handler(req("/v1/status?agent=TestMuse", { token: "agent-token" }));
  assert.equal(history.status, 200);
  assert.equal((await history.json()).statuses.length, 1);

  // agent 省略（全件）は admin のみ
  assert.equal((await handler(req("/v1/status", { token: "agent-token" }))).status, 403);
  assert.equal((await handler(req("/v1/status", { token: "admin-token" }))).status, 200);
});

test("POST /v1/drift-proposal", async () => {
  const { store, handler } = await setup();
  const res = await handler(req("/v1/drift-proposal", {
    method: "POST", token: "agent-token",
    body: {
      agent: "TestMuse", kind: "script", target: "tool.sh",
      proposed_sha256: sha("tool v2"), reason: "local fix worth adopting",
    },
  }));
  assert.equal(res.status, 201);
  assert.equal(store._driftProposals.length, 1);
  assert.equal(store._driftProposals[0].state, "open");

  const bad = await handler(req("/v1/drift-proposal", {
    method: "POST", token: "agent-token",
    body: { agent: "TestMuse", kind: "script", target: "tool.sh", body: "x" },
  }));
  assert.equal(bad.status, 400);
});

test("MCP: initialize, tools/list, tools/call", async () => {
  const { handler } = await setup();
  const rpc = (body, token = "agent-token") =>
    handler(req("/mcp", { method: "POST", token, body }));

  const init = await (await rpc({
    jsonrpc: "2.0", id: 1, method: "initialize",
    params: { protocolVersion: "2025-03-26" },
  })).json();
  assert.equal(init.result.serverInfo.name, "muse-brain-sync");

  const list = await (await rpc({ jsonrpc: "2.0", id: 2, method: "tools/list" })).json();
  assert.deepEqual(
    list.result.tools.map((t) => t.name),
    ["report_status", "get_status_history"],
  );

  const reported = await (await rpc({
    jsonrpc: "2.0", id: 4, method: "tools/call",
    params: { name: "report_status", arguments: { status: conformingStatus() } },
  })).json();
  assert.equal(reported.result.structuredContent.ok, true);

  const history = await (await rpc({
    jsonrpc: "2.0", id: 6, method: "tools/call",
    params: { name: "get_status_history", arguments: { agent: "TestMuse", limit: 5 } },
  })).json();
  assert.equal(history.result.structuredContent.statuses.length, 1);

  // 権限外 agent は tool error になる（JSON-RPC 自体は成功）
  const forbidden = await (await rpc({
    jsonrpc: "2.0", id: 7, method: "tools/call",
    params: { name: "get_status_history", arguments: { agent: "OtherMuse" } },
  })).json();
  assert.equal(forbidden.result.isError, true);

  // 廃止した desired 系ツールは unknown tool
  const removed = await (await rpc({
    jsonrpc: "2.0", id: 9, method: "tools/call",
    params: { name: "get_desired_state", arguments: { agent: "TestMuse" } },
  })).json();
  assert.equal(removed.error.code, -32602);

  // 通知は 202、未知メソッドは JSON-RPC error
  const notification = await rpc({ jsonrpc: "2.0", method: "notifications/initialized" });
  assert.equal(notification.status, 202);
  const unknown = await (await rpc({ jsonrpc: "2.0", id: 8, method: "nope" })).json();
  assert.equal(unknown.error.code, -32601);
});

test("admin endpoints: auth scope, issue/rotate/revoke tokens, summary", async () => {
  const { handler, store } = await setup();

  // 非 admin は 403、未認証は 401
  assert.equal(
    (await handler(req("/v1/admin/agents", { token: "agent-token" }))).status, 403);
  assert.equal((await handler(req("/v1/admin/agents"))).status, 401);

  // issue: 平文トークンは応答で1回だけ、保存は hash
  const issued = await handler(req("/v1/admin/agents", {
    method: "POST", token: "admin-token", body: { agent: "NewMuse" },
  }));
  assert.equal(issued.status, 201);
  const issuedBody = await issued.json();
  assert.equal(issuedBody.agent, "NewMuse");
  assert.ok(typeof issuedBody.token === "string" && issuedBody.token.length > 20);
  assert.equal(await store.findAgentByTokenHash(sha(issuedBody.token)), "NewMuse");

  // 発行トークンで自 agent の status 履歴を読める（空）
  const own = await handler(req("/v1/status?agent=NewMuse", {
    token: issuedBody.token,
  }));
  assert.equal(own.status, 200);
  assert.deepEqual((await own.json()).statuses, []);

  // list: hash も token も返さない
  const list = await handler(req("/v1/admin/agents", { token: "admin-token" }));
  assert.equal(list.status, 200);
  const listed = await list.json();
  assert.ok(listed.agents.some((a) => a.agent === "NewMuse" && a.disabled === false));
  assert.ok(!JSON.stringify(listed).includes(issuedBody.token));
  assert.ok(!JSON.stringify(listed).includes(sha(issuedBody.token)));

  // summary: status 報告後に conformance と drift_count が集計される
  const post = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal(post.status, 201);
  const summary = await handler(req("/v1/admin/summary", { token: "admin-token" }));
  assert.equal(summary.status, 200);
  const rows = (await summary.json()).agents;
  const testMuse = rows.find((r) => r.agent === "TestMuse");
  assert.equal(testMuse.conformance, "ok");
  assert.equal(testMuse.drift_count, 0);
  assert.equal(testMuse.last_used_at, "2026-12-21T00:02:00.000Z");
  const newMuse = rows.find((r) => r.agent === "NewMuse");
  assert.equal(newMuse.conformance, "unknown");

  // rotate: 旧トークンは無効、新トークンは有効
  const rotated = await handler(req("/v1/admin/agents", {
    method: "POST", token: "admin-token", body: { agent: "NewMuse" },
  }));
  const rotatedBody = await rotated.json();
  assert.notEqual(rotatedBody.token, issuedBody.token);
  // 未認証（旧トークン含む）の未知パスは 401、認証済みの未知パスだけ 404
  assert.equal(
    (await handler(req("/v1/gone", { token: issuedBody.token }))).status, 401);
  assert.equal(
    (await handler(req("/v1/gone", { token: rotatedBody.token }))).status, 404);
  // 旧トークンで status を読むと 401
  assert.equal(
    (await handler(req("/v1/status?agent=NewMuse", { token: issuedBody.token }))).status,
    401);

  // revoke: 無効化後は 401、404 on unknown
  const revoked = await handler(req("/v1/admin/agents?agent=NewMuse", {
    method: "DELETE", token: "admin-token",
  }));
  assert.equal(revoked.status, 200);
  assert.equal(
    (await handler(req("/v1/status?agent=NewMuse", { token: rotatedBody.token }))).status,
    401);
  const missing = await handler(req("/v1/admin/agents?agent=NoSuch", {
    method: "DELETE", token: "admin-token",
  }));
  assert.equal(missing.status, 404);

  // 監査ログ: 発行/無効化が記録される（非 admin は 403）
  const events = await handler(req("/v1/admin/events?limit=10", {
    token: "admin-token",
  }));
  assert.equal(events.status, 200);
  const names = (await events.json()).events.map((e) => e.event);
  assert.ok(names.includes("token_issue_or_rotate"));
  assert.ok(names.includes("token_disable"));
  assert.equal(
    (await handler(req("/v1/admin/events", { token: "agent-token" }))).status, 403);
});

test("request signature is enforced when enabled", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  const now = () => new Date("2026-12-21T00:02:00Z");
  const handler = createHandler({
    store, adminTokenHash: sha("admin-token"), now, requireSignature: true,
  });
  const ts = Math.floor(now().getTime() / 1000);
  let nonceSeq = 0;
  const sign = (path, token, bodyStr, timestamp = ts, nonce = null) => {
    nonceSeq += 1;
    const n = nonce || `nonce-${String(nonceSeq).padStart(16, "0")}`;
    const sig = createHmac("sha256", token)
      .update(`${timestamp}\n${n}\nGET\n${path}\n${bodyStr}`).digest("hex");
    return {
      authorization: `Bearer ${token}`,
      "x-brain-timestamp": String(timestamp),
      "x-brain-nonce": n,
      "x-brain-signature": `sha256=${sig}`,
    };
  };
  const path = "/v1/status?agent=TestMuse";
  const ok = await handler(new Request(`https://sync.example${path}`, {
    headers: sign(path, "agent-token", ""),
  }));
  assert.equal(ok.status, 200);

  const missing = await handler(req(path, { token: "agent-token" }));
  assert.equal(missing.status, 401);

  const stale = await handler(new Request(`https://sync.example${path}`, {
    headers: sign(path, "agent-token", "", ts - 3600),
  }));
  assert.equal(stale.status, 401);

  const tampered = await handler(new Request(`https://sync.example${path}`, {
    headers: sign("/v1/status?agent=OtherMuse", "agent-token", ""),
  }));
  assert.equal(tampered.status, 401);

  // replay: 同一 nonce/署名の再利用は拒否
  const headers = sign(path, "agent-token", "");
  const first = await handler(new Request(`https://sync.example${path}`, {
    headers,
  }));
  assert.equal(first.status, 200);
  const replay = await handler(new Request(`https://sync.example${path}`, {
    headers,
  }));
  assert.equal(replay.status, 401);
  assert.equal((await replay.json()).error, "replayed request");

  // nonce なしは拒否
  const noNonce = sign(path, "agent-token", "");
  delete noNonce["x-brain-nonce"];
  const missingNonce = await handler(new Request(`https://sync.example${path}`, {
    headers: noNonce,
  }));
  assert.equal(missingNonce.status, 401);
});

test("per-agent rate limit returns 429 when exceeded", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  const handler = createHandler({
    store, rateLimitPerMin: 2,
    now: () => new Date("2026-12-21T00:02:00Z"),
  });
  for (let i = 0; i < 2; i++) {
    const res = await handler(req("/v1/status", {
      method: "POST", token: "agent-token", body: conformingStatus(),
    }));
    assert.equal(res.status, 201);
  }
  const third = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal(third.status, 429);
});

test("status payload: unknown fields rejected at every level", async () => {
  const { handler } = await setup();
  const cases = [];
  const top = conformingStatus({ note: "extra" });
  cases.push(top);
  const drift = conformingStatus({
    conformance: "drift",
    drifts: [{
      kind: "script", target: "tool.sh", reason: "hash_mismatch",
      expected_sha256: sha("tool v1"), actual_sha256: null, memo: "x",
    }],
  });
  cases.push(drift);
  const measured = conformingStatus();
  measured.measured.extra = [];
  cases.push(measured);
  const script = conformingStatus();
  script.measured.scripts[0].size = 123;
  cases.push(script);
  const core = conformingStatus();
  core.measured.core_files[0].owner = "x";
  cases.push(core);
  const hook = conformingStatus();
  hook.measured.hooks[0].command = "x";
  cases.push(hook);
  const client = conformingStatus({ client: { version: "0.1.0", host: "x" } });
  cases.push(client);
  for (const payload of cases) {
    assert.match(validateStatusPayload(payload), /unknown field/);
    const res = await handler(req("/v1/status", {
      method: "POST", token: "agent-token", body: payload,
    }));
    assert.equal(res.status, 400);
  }
});

test("status payload: real client shape accepted, lengths still enforced", () => {
  // tools/client_measure.py build_status / measure_local の実フィールド
  const real = conformingStatus({
    desired_source: "api",
    client: { version: "0.1.0", platform: "Linux" },
  });
  real.measured.scripts[0].location = "repo";
  real.measured.scripts[0].is_symlink = false;
  real.measured.core_files[0].method = "symlink";
  real.measured.core_files[0].location = "home";
  real.measured.core_files[0].is_symlink = true;
  assert.equal(validateStatusPayload(real), null);

  const longReason = conformingStatus({
    conformance: "drift",
    drifts: [{
      kind: "script", target: "tool.sh", reason: "x".repeat(129),
      expected_sha256: null, actual_sha256: null,
    }],
  });
  assert.match(validateStatusPayload(longReason), /reason invalid/);
  const longTarget = conformingStatus({
    conformance: "drift",
    drifts: [{
      kind: "script", target: "x".repeat(513), reason: "hash_mismatch",
      expected_sha256: null, actual_sha256: null,
    }],
  });
  assert.match(validateStatusPayload(longTarget), /kind\/target invalid/);
});

test("drift-proposal: unknown fields rejected", () => {
  assert.match(
    validateDriftProposal({
      agent: "TestMuse", kind: "script", target: "tool.sh", memo: "x",
    }),
    /unknown field/,
  );
  assert.match(
    validateDriftProposal({
      agent: "TestMuse", kind: "script", target: "tool.sh",
      reason: "x".repeat(501),
    }),
    /reason invalid/,
  );
});

test("GET status is rate limited per agent, admin exempt", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  const handler = createHandler({
    store, adminTokenHash: sha("admin-token"), rateLimitPerMin: 2,
    now: () => new Date("2026-12-21T00:02:00Z"),
  });
  assert.equal(
    (await handler(req("/v1/status?agent=TestMuse",
      { token: "agent-token" }))).status, 200);
  assert.equal(
    (await handler(req("/v1/status?agent=TestMuse",
      { token: "agent-token" }))).status, 200);
  assert.equal(
    (await handler(req("/v1/status?agent=TestMuse",
      { token: "agent-token" }))).status, 429);
  // admin は免除、health は公開のまま
  assert.equal(
    (await handler(req("/v1/status?agent=TestMuse",
      { token: "admin-token" }))).status, 200);
  assert.equal((await handler(req("/v1/health"))).status, 200);
});

test("POST /v1/status stores client-declared conformance as-is", async () => {
  const { store, handler } = await setup();
  // サーバ側で再照合しない: クライアント申告の conformance/drifts を保存する
  const drifted = conformingStatus({
    conformance: "drift",
    drifts: [{
      kind: "script", target: "tool.sh", reason: "hash_mismatch",
      expected_sha256: sha("tool v1"), actual_sha256: sha("tampered"),
    }],
    core_hashes: { "AGENTS.md": sha("agents") },
    home_ahead: [{
      kind: "core_file", target: "MEMORY.md", reason: "home_ahead",
      expected_sha256: sha("memory"), actual_sha256: sha("memory-home"),
    }],
  });
  const res = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: drifted,
  }));
  assert.equal(res.status, 201);
  assert.equal((await res.json()).conformance, "drift");
  assert.equal(store._statuses[0].conformance, "drift");
  assert.equal(store._statuses[0].payload.home_ahead[0].target, "MEMORY.md");
  assert.equal(store._statuses[0].desired_commit, "abc1234");
  assert.equal(store._statuses[0].payload.core_hashes["AGENTS.md"], sha("agents"));
  assert.equal(store._driftEvents.length, 1);
  assert.equal(store._driftEvents[0].target, "tool.sh");
  const summary = await handler(req("/v1/admin/summary", {
    token: "admin-token",
  }));
  const row = (await summary.json()).agents.find((r) => r.agent === "TestMuse");
  assert.equal(row.conformance, "drift");
  assert.equal(row.drift_count, 1);
  assert.equal(row.desired_commit, "abc1234");

  const ok = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal((await ok.json()).conformance, "ok");
  assert.equal(store._statuses[1].conformance, "ok");
  assert.equal(store._statuses[1].payload.drifts.length, 0);
});

test("unauthenticated requests are rate limited per client IP", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  const handler = createHandler({
    store, now: () => new Date("2026-12-21T00:02:00Z"),
    ipRateLimitPerMin: 2,
  });
  const ip = { "cf-connecting-ip": "203.0.113.7" };
  for (let i = 0; i < 2; i++) {
    const res = await handler(req("/v1/status", {
      method: "POST", headers: ip, body: conformingStatus(),
    }));
    assert.equal(res.status, 401);
  }
  const blocked = await handler(req("/v1/status", {
    method: "POST", headers: ip, body: conformingStatus(),
  }));
  assert.equal(blocked.status, 429);
  // 別 IP は影響を受けない
  const other = await handler(req("/v1/status", {
    method: "POST", headers: { "cf-connecting-ip": "198.51.100.9" },
    body: conformingStatus(),
  }));
  assert.equal(other.status, 401);
  // health は公開のまま（IP 制限の対象外）
  for (let i = 0; i < 3; i++) {
    assert.equal(
      (await handler(req("/v1/health", { headers: ip }))).status, 200);
  }
});

test("unknown paths do not reveal route existence without auth", async () => {
  const { handler } = await setup();
  assert.equal((await handler(req("/nope"))).status, 401);
  assert.equal(
    (await handler(req("/nope", { token: "wrong" }))).status, 401);
  assert.equal(
    (await handler(req("/nope", { token: "agent-token" }))).status, 404);
});

test("D1 failures return 503 d1_unavailable without internal details; non-D1 decisions still work", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  const leaky = async () => {
    throw new Error("D1_ERROR: daily row read limit exceeded secret-internal-detail");
  };
  for (const m of ["consumeRateLimit", "findAgentByTokenHash", "insertStatus", "listStatus"]) {
    store[m] = leaky;
  }
  const handler = createHandler({
    store, adminTokenHash: sha("admin-token"),
    now: () => new Date("2026-12-27T00:02:00Z"),
  });

  // health is public and does not touch D1
  const health = await handler(req("/v1/health"));
  assert.equal(health.status, 200);

  // POST /v1/status with D1 rate-limit failure is fail-closed 503
  const post = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal(post.status, 503);
  const postBody = await post.json();
  assert.deepEqual(postBody, { error: "d1_unavailable" });
  const postText = JSON.stringify(postBody);
  assert.ok(!postText.includes("D1_ERROR"));
  assert.ok(!postText.includes("secret-internal-detail"));

  // no token also fails closed at the IP rate-limit D1 write (503, not 401)
  const anon = await handler(req("/v1/status", {
    method: "POST", body: conformingStatus(),
  }));
  assert.equal(anon.status, 503);
  assert.equal((await anon.json()).error, "d1_unavailable");

  // D1-independent decisions are returned before D1-dependent checks
  const desired = await handler(req("/v1/desired?agent=TestMuse", { token: "agent-token" }));
  assert.equal(desired.status, 410);
  const unknownAuthed = await handler(req("/nope", { token: "agent-token" }));
  assert.equal(unknownAuthed.status, 404);
  const unknownAnon = await handler(req("/nope"));
  assert.equal(unknownAnon.status, 401);
  const getStatus = await handler(req("/v1/status?agent=TestMuse", { token: "agent-token" }));
  assert.equal(getStatus.status, 503);
  assert.equal((await getStatus.json()).error, "d1_unavailable");
});

test("D1 failure on status save/MCP returns 503 while 401/400/404/410 stay intact", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  const handler = createHandler({
    store, adminTokenHash: sha("admin-token"),
    now: () => new Date("2026-12-27T00:02:00Z"),
  });
  // Rate limit and auth still work; only status persistence fails.
  store.insertStatus = async () => {
    throw new Error("D1_ERROR: row write limit exceeded");
  };

  // Auth failure remains 401; unknown path remains 404; desired remains 410.
  assert.equal((await handler(req("/v1/status", {
    method: "POST", token: "wrong-token", body: conformingStatus(),
  }))).status, 401);
  assert.equal((await handler(req("/nope", { token: "agent-token" }))).status, 404);
  assert.equal((await handler(req("/v1/desired?agent=TestMuse", {
    token: "agent-token",
  }))).status, 410);

  // Payload validation remains 400 and happens before D1 insert.
  const bad = await handler(req("/v1/status", {
    method: "POST", token: "agent-token",
    body: conformingStatus({ unexpected: "x" }),
  }));
  assert.equal(bad.status, 400);
  assert.match((await bad.json()).error, /unknown field/);

  // Valid payload hits D1 insert failure -> 503 with reason code only.
  const failed = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal(failed.status, 503);
  const body = await failed.json();
  assert.deepEqual(body, { error: "d1_unavailable" });
  assert.ok(!JSON.stringify(body).includes("D1_ERROR"));

  // MCP report_status propagates the same 503 instead of becoming a 200 tool error.
  const mcp = await handler(req("/mcp", {
    method: "POST", token: "agent-token",
    body: {
      jsonrpc: "2.0", id: 11, method: "tools/call",
      params: { name: "report_status", arguments: { status: conformingStatus() } },
    },
  }));
  assert.equal(mcp.status, 503);
  assert.equal((await mcp.json()).error, "d1_unavailable");

  // GET status history fails on D1 read -> 503.
  store.listStatus = async () => { throw new Error("D1_ERROR: row read limit exceeded"); };
  const history = await handler(req("/v1/status?agent=TestMuse", { token: "agent-token" }));
  assert.equal(history.status, 503);
  assert.equal((await history.json()).error, "d1_unavailable");
});

test("IP rate-limit D1 failure is fail-closed 503 except D1-independent routes", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
  });
  store.consumeRateLimit = async () => {
    throw new Error("D1_ERROR: rate_limits unavailable");
  };
  const handler = createHandler({
    store, adminTokenHash: sha("admin-token"),
    now: () => new Date("2026-12-27T00:02:00Z"),
  });
  const blocked = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal(blocked.status, 503);
  assert.equal((await blocked.json()).error, "d1_unavailable");

  // D1-independent decisions are returned even when the IP limiter's D1 is down.
  assert.equal((await handler(req("/v1/health"))).status, 200);
  assert.equal((await handler(req("/v1/desired?agent=TestMuse", {
    token: "agent-token",
  }))).status, 410);
  assert.equal((await handler(req("/nope", { token: "agent-token" }))).status, 404);
  assert.equal((await handler(req("/nope"))).status, 401);
});
