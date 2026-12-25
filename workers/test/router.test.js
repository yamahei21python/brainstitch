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
  checkConformance, validateDesired, validateDriftProposal,
  validateStatusPayload,
} from "../src/validate.js";

const sha = (text) => createHash("sha256").update(text).digest("hex");

const DESIRED = {
  schema: 1,
  commit: "abc1234",
  generated_at: "2026-12-21T00:00:00Z",
  agent: "TestMuse",
  hooks: [{ id: "muse-brain-heal", poll_sec: 300, script_sha256: sha("heal") }],
  core_files: [{ key: "AGENTS.md", sha256: sha("agents"), method: "symlink" }],
  scripts: [{ path: "tool.sh", sha256: sha("tool v1") }],
};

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
    desired: { TestMuse: DESIRED },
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

test("GET /v1/desired is scoped to own agent, admin can read any", async () => {
  const { handler } = await setup();
  const own = await handler(req("/v1/desired?agent=TestMuse", { token: "agent-token" }));
  assert.equal(own.status, 200);
  assert.equal((await own.json()).commit, "abc1234");

  const other = await handler(req("/v1/desired?agent=TestMuse", { token: "other-token" }));
  assert.equal(other.status, 403);

  const admin = await handler(req("/v1/desired?agent=TestMuse", { token: "admin-token" }));
  assert.equal(admin.status, 200);

  const missing = await handler(req("/v1/desired?agent=OtherMuse", { token: "admin-token" }));
  assert.equal(missing.status, 404);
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

test("checkConformance re-detects tampering server-side", () => {
  const ok = checkConformance(DESIRED, conformingStatus().measured);
  assert.equal(ok.conformance, "ok");

  const tampered = conformingStatus().measured;
  tampered.scripts[0].sha256 = sha("tampered");
  tampered.hooks[0].poll_sec = 60;
  const result = checkConformance(DESIRED, tampered);
  assert.equal(result.conformance, "drift");
  assert.deepEqual(
    result.drifts.map((d) => d.reason).sort(),
    ["hash_mismatch", "poll_mismatch"],
  );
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
    ["get_desired_state", "report_status", "check_conformance", "get_status_history"],
  );

  const desired = await (await rpc({
    jsonrpc: "2.0", id: 3, method: "tools/call",
    params: { name: "get_desired_state", arguments: { agent: "TestMuse" } },
  })).json();
  assert.equal(desired.result.structuredContent.commit, "abc1234");
  assert.equal(desired.result.isError, false);

  const reported = await (await rpc({
    jsonrpc: "2.0", id: 4, method: "tools/call",
    params: { name: "report_status", arguments: { status: conformingStatus() } },
  })).json();
  assert.equal(reported.result.structuredContent.ok, true);

  const conformance = await (await rpc({
    jsonrpc: "2.0", id: 5, method: "tools/call",
    params: { name: "check_conformance", arguments: { agent: "TestMuse" } },
  })).json();
  assert.equal(conformance.result.structuredContent.conformance, "ok");

  const history = await (await rpc({
    jsonrpc: "2.0", id: 6, method: "tools/call",
    params: { name: "get_status_history", arguments: { agent: "TestMuse", limit: 5 } },
  })).json();
  assert.equal(history.result.structuredContent.statuses.length, 1);

  // 権限外 agent は tool error になる（JSON-RPC 自体は成功）
  const forbidden = await (await rpc({
    jsonrpc: "2.0", id: 7, method: "tools/call",
    params: { name: "get_desired_state", arguments: { agent: "OtherMuse" } },
  })).json();
  assert.equal(forbidden.result.isError, true);

  // 通知は 202、未知メソッドは JSON-RPC error
  const notification = await rpc({ jsonrpc: "2.0", method: "notifications/initialized" });
  assert.equal(notification.status, 202);
  const unknown = await (await rpc({ jsonrpc: "2.0", id: 8, method: "nope" })).json();
  assert.equal(unknown.error.code, -32601);
});

test("validateDesired rejects duplicate keys and bad shapes", () => {
  const base = () => JSON.parse(JSON.stringify(DESIRED));
  const dupScripts = base();
  dupScripts.scripts.push({ ...dupScripts.scripts[0] });
  assert.match(validateDesired(dupScripts), /duplicate path/);

  const dupCore = base();
  dupCore.core_files.push({ ...dupCore.core_files[0] });
  assert.match(validateDesired(dupCore), /duplicate key/);

  const dupHooks = base();
  dupHooks.hooks.push({ ...dupHooks.hooks[0] });
  assert.match(validateDesired(dupHooks), /duplicate id/);

  const badMethod = base();
  badMethod.core_files[0].method = "rename";
  assert.match(validateDesired(badMethod), /method invalid/);

  const ok = base();
  ok.core_files[0].source = "agents/TestMuse/AGENTS.md";
  ok.core_files[0].enabled = true;
  assert.equal(validateDesired(ok), null);

  const legacy = base();
  legacy.core_files[0].key = "build/AGENTS.TestMuse.md";
  assert.match(validateDesired(legacy), /legacy key/);

  const v2 = base();
  v2.schema = 2;
  assert.equal(validateDesired(v2), null);
  const v3 = base();
  v3.schema = 3;
  assert.match(validateDesired(v3), /schema/);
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

test("ETag / If-None-Match on GET /v1/desired", async () => {
  const { handler } = await setup();
  const first = await handler(req("/v1/desired?agent=TestMuse", {
    token: "agent-token",
  }));
  assert.equal(first.status, 200);
  const etag = first.headers.get("etag");
  assert.match(etag, /^"[0-9a-f]{32}"$/);
  assert.equal((await first.json()).commit, "abc1234");

  const cached = await handler(new Request(
    "https://sync.example/v1/desired?agent=TestMuse", {
      headers: {
        authorization: "Bearer agent-token",
        "if-none-match": etag,
      },
    },
  ));
  assert.equal(cached.status, 304);
  assert.equal(cached.headers.get("etag"), etag);

  const changed = await handler(new Request(
    "https://sync.example/v1/desired?agent=TestMuse", {
      headers: {
        authorization: "Bearer agent-token",
        "if-none-match": '"deadbeef"',
      },
    },
  ));
  assert.equal(changed.status, 200);
});

test("content-addressable desired blob pointer is resolved", async () => {
  const blob = sha(JSON.stringify(DESIRED));
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
    desired: { TestMuse: { $blob: blob } },
    desiredBlobs: { [blob]: JSON.stringify(DESIRED) },
  });
  const handler = createHandler({ store });
  const res = await handler(req("/v1/desired?agent=TestMuse", {
    token: "agent-token",
  }));
  assert.equal(res.status, 200);
  assert.equal((await res.json()).agent, "TestMuse");
});

test("request signature is enforced when enabled", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
    desired: { TestMuse: DESIRED },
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
  const path = "/v1/desired?agent=TestMuse";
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
    headers: sign("/v1/desired?agent=OtherMuse", "agent-token", ""),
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
    desired: { TestMuse: DESIRED },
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

test("drift-proposal and desired: unknown fields rejected", () => {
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
  const desired = JSON.parse(JSON.stringify(DESIRED));
  desired.extra = true;
  assert.match(validateDesired(desired), /unknown field/);
  const desiredHook = JSON.parse(JSON.stringify(DESIRED));
  desiredHook.hooks[0].command = "x";
  assert.match(validateDesired(desiredHook), /unknown field/);
  // desired_state.py の実フィールドは通る
  const realDesired = JSON.parse(JSON.stringify(DESIRED));
  realDesired.dirty = false;
  realDesired.hooks[0].execution = "local";
  realDesired.hooks[0].centralized = false;
  realDesired.hooks[0].script = "heal.sh";
  realDesired.hooks[0].script_path = "tools-dist/hooks/heal.sh";
  realDesired.hooks[0].monitored_by_heartbeat = true;
  realDesired.hooks[0].wake_summary = "heal";
  realDesired.core_files[0].source = "AGENTS.md";
  realDesired.core_files[0].enabled = true;
  assert.equal(validateDesired(realDesired), null);
});

test("GET desired/status are rate limited per agent", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
    desired: { TestMuse: DESIRED },
  });
  const handler = createHandler({
    store, adminTokenHash: sha("admin-token"), rateLimitPerMin: 2,
    now: () => new Date("2026-12-21T00:02:00Z"),
  });
  assert.equal(
    (await handler(req("/v1/desired?agent=TestMuse",
      { token: "agent-token" }))).status, 200);
  assert.equal(
    (await handler(req("/v1/status?agent=TestMuse",
      { token: "agent-token" }))).status, 200);
  assert.equal(
    (await handler(req("/v1/desired?agent=TestMuse",
      { token: "agent-token" }))).status, 429);
  // admin は免除、health は公開のまま
  assert.equal(
    (await handler(req("/v1/desired?agent=TestMuse",
      { token: "admin-token" }))).status, 200);
  assert.equal((await handler(req("/v1/health"))).status, 200);
});

test("POST /v1/status recomputes conformance server-side", async () => {
  const { store, handler } = await setup();
  // クライアントは ok と申告するが measured の script hash は改ざん
  const forged = conformingStatus();
  forged.measured.scripts[0].sha256 = sha("tampered");
  const res = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: forged,
  }));
  assert.equal(res.status, 201);
  assert.equal((await res.json()).conformance, "drift");
  assert.equal(store._statuses[0].conformance, "drift");
  assert.equal(store._driftEvents.length, 1);
  assert.equal(store._driftEvents[0].target, "tool.sh");
  const summary = await handler(req("/v1/admin/summary", {
    token: "admin-token",
  }));
  const row = (await summary.json()).agents.find((r) => r.agent === "TestMuse");
  assert.equal(row.conformance, "drift");
  assert.equal(row.drift_count, 1);

  // 逆: クライアントは drift と申告するが measured は適合 → サーバは ok
  const claimed = conformingStatus({
    conformance: "drift",
    drifts: [{
      kind: "script", target: "tool.sh", reason: "hash_mismatch",
      expected_sha256: sha("tool v1"), actual_sha256: sha("nope"),
    }],
  });
  const ok = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: claimed,
  }));
  assert.equal((await ok.json()).conformance, "ok");
  assert.equal(store._statuses[1].conformance, "ok");
  assert.equal(store._statuses[1].payload.drifts.length, 0);
  assert.equal(store._driftEvents.length, 1);
});

test("POST /v1/status stores unknown when desired is unavailable", async () => {
  const store = createMemoryStore({ agents: { TestMuse: sha("agent-token") } });
  const handler = createHandler({
    store, now: () => new Date("2026-12-21T00:02:00Z"),
  });
  const res = await handler(req("/v1/status", {
    method: "POST", token: "agent-token", body: conformingStatus(),
  }));
  assert.equal(res.status, 201);
  assert.equal((await res.json()).conformance, "unknown");
  assert.equal(store._statuses[0].conformance, "unknown");
  assert.equal(store._driftEvents.length, 0);
});

test("unauthenticated requests are rate limited per client IP", async () => {
  const store = createMemoryStore({
    agents: { TestMuse: sha("agent-token") },
    desired: { TestMuse: DESIRED },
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
