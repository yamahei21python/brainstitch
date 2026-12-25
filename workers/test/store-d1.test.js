// store-d1.js の SQL を node:sqlite（in-memory）で実際に実行して検証する。
// node:sqlite が無い Node では skip する。

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

import { createD1Store } from "../src/store-d1.js";

let DatabaseSync = null;
try {
  ({ DatabaseSync } = await import("node:sqlite"));
} catch {
  DatabaseSync = null;
}
const skip = DatabaseSync ? false : "node:sqlite unavailable";

const SCHEMA = readFileSync(new URL("../schema.sql", import.meta.url), "utf8");
const sha = (text) => createHash("sha256").update(text).digest("hex");

function makeStmt(db, sql, args = []) {
  return {
    bind(...values) { return makeStmt(db, sql, values); },
    async first() {
      return db.prepare(sql).get(...args) ?? null;
    },
    async all() {
      return { results: db.prepare(sql).all(...args) };
    },
    async run() {
      const info = db.prepare(sql).run(...args);
      return {
        meta: {
          changes: Number(info.changes),
          last_row_id: Number(info.lastInsertRowid),
        },
      };
    },
  };
}

function makeD1(db) {
  return {
    prepare(sql) { return makeStmt(db, sql); },
    async batch(statements) {
      const out = [];
      for (const stmt of statements) out.push(await stmt.run());
      return out;
    },
    async exec(sql) { db.exec(sql); },
  };
}

function makeKV(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    _map: map,
    async get(key) { return map.has(key) ? map.get(key) : null; },
  };
}

function setup() {
  const db = new DatabaseSync(":memory:");
  db.exec(SCHEMA);
  const kv = makeKV();
  const store = createD1Store({ DB: makeD1(db), DESIRED_KV: kv });
  return { db, kv, store };
}

test("schema.sql is idempotent and creates expected tables", { skip }, () => {
  const db = new DatabaseSync(":memory:");
  db.exec(SCHEMA);
  db.exec(SCHEMA);
  const names = db.prepare(
    "SELECT name FROM sqlite_master WHERE type='table'").all()
    .map((r) => r.name);
  for (const name of ["agents", "status_reports", "drift_events",
    "drift_proposals", "rate_limits", "admin_events", "agent_activity",
    "request_nonces"]) {
    assert.ok(names.includes(name), `missing table ${name}`);
  }
});

test("agents: upsert / rotate / disable / activity / admin events", { skip }, async () => {
  const { store } = setup();
  await store.upsertAgent("A", sha("tok1"), "2026-01-01T00:00:00Z");
  assert.equal(await store.findAgentByTokenHash(sha("tok1")), "A");
  let list = await store.listAgents();
  assert.deepEqual(
    list.map((r) => ({
      agent: r.agent, disabled: r.disabled, last_used_at: r.last_used_at,
    })),
    [{ agent: "A", disabled: false, last_used_at: null }],
  );

  await store.touchAgentActivity("A", "2026-01-02T00:00:00.000Z");
  list = await store.listAgents();
  assert.equal(list[0].last_used_at, "2026-01-02T00:00:00.000Z");

  // rotate: 旧 token は引けず、新 token が引ける。created_at も更新される
  await store.upsertAgent("A", sha("tok2"), "2026-01-03T00:00:00Z");
  assert.equal(await store.findAgentByTokenHash(sha("tok1")), null);
  assert.equal(await store.findAgentByTokenHash(sha("tok2")), "A");
  list = await store.listAgents();
  assert.equal(list[0].created_at, "2026-01-03T00:00:00Z");

  await store.insertAdminEvent(
    "token_issue_or_rotate", "admin", "A", "2026-01-03T00:00:00Z");
  await store.disableAgent("A");
  await store.insertAdminEvent(
    "token_disable", "admin", "A", "2026-01-04T00:00:00Z");
  assert.equal(await store.findAgentByTokenHash(sha("tok2")), null);
  list = await store.listAgents();
  assert.equal(list[0].disabled, true);

  const events = await store.listAdminEvents(10);
  assert.deepEqual(events.map((e) => e.event),
    ["token_disable", "token_issue_or_rotate"]);
  assert.equal(events[0].actor, "admin");
});

test("desired: inline and content-addressable blob pointer", { skip }, async () => {
  const { kv, store } = setup();
  const desired = { schema: 1, agent: "A", commit: "abc" };
  kv._map.set("desired:A", JSON.stringify(desired));
  assert.deepEqual(await store.getDesired("A"), desired);

  const text = JSON.stringify(desired);
  const digest = sha(text);
  kv._map.set("desired:A", JSON.stringify({ $blob: digest }));
  kv._map.set(`desired-blob:${digest}`, text);
  assert.deepEqual(await store.getDesired("A"), desired);

  kv._map.set("desired:A", JSON.stringify({ $blob: "0".repeat(64) }));
  assert.equal(await store.getDesired("A"), null);

  kv._map.set("desired:A", "{not json");
  assert.equal(await store.getDesired("A"), null);
  assert.equal(await createD1Store({ DB: makeD1(new DatabaseSync(":memory:")), DESIRED_KV: null })
    .getDesired("A"), null);
});

test("status / drift events / proposals persist and parse payload", { skip }, async () => {
  const { db, store } = setup();
  await store.upsertAgent("A", sha("tok"), "2026-01-01T00:00:00Z");
  const payload = {
    schema: 1, agent: "A", conformance: "drift", drifts: [
      { kind: "script", target: "tool.sh", reason: "missing" },
    ],
  };
  const id = await store.insertStatus({
    agent: "A", reported_at: "2026-01-01T00:00:00Z",
    received_at: "2026-01-01T00:00:01Z", desired_commit: "abc",
    conformance: "drift", payload,
  });
  assert.equal(id, 1);
  await store.insertDriftEvents(id, "A", "2026-01-01T00:00:01Z", [
    { kind: "script", target: "tool.sh", reason: "missing",
      expected_sha256: "a".repeat(64), actual_sha256: null },
  ]);
  const driftRows = db.prepare("SELECT * FROM drift_events").all();
  assert.equal(driftRows.length, 1);
  assert.equal(driftRows[0].status_id, 1);
  assert.equal(driftRows[0].target, "tool.sh");

  const id2 = await store.insertStatus({
    agent: "A", reported_at: "2026-01-01T00:01:00Z",
    received_at: "2026-01-01T00:01:01Z", desired_commit: "abc",
    conformance: "ok", payload: { schema: 1, agent: "A", drifts: [] },
  });
  assert.equal(id2, 2);
  const rows = await store.listStatus("A", 5);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].id, 2);
  assert.equal(rows[0].payload.agent, "A");
  assert.equal((await store.latestStatus("A")).id, 2);
  assert.equal(await store.latestStatus("none"), null);

  const proposalId = await store.insertDriftProposal({
    agent: "A", created_at: "2026-01-01T00:02:00Z",
    kind: "script", target: "tool.sh",
    proposed_sha256: "b".repeat(64), reason: "new version",
  });
  assert.equal(proposalId, 1);
  const prop = db.prepare("SELECT * FROM drift_proposals WHERE id = ?").get(proposalId);
  assert.equal(prop.state, "open");
  assert.equal(prop.agent, "A");
});

test("rate limit windows and prune", { skip }, async () => {
  const { db, store } = setup();
  assert.equal(await store.consumeRateLimit("A", 60, 2, 120), true);
  assert.equal(await store.consumeRateLimit("A", 60, 2, 121), true);
  assert.equal(await store.consumeRateLimit("A", 60, 2, 122), false);
  assert.equal(await store.consumeRateLimit("A", 60, 2, 180), true);

  const rows = db.prepare("SELECT window_start, count FROM rate_limits ORDER BY window_start").all();
  assert.deepEqual(rows.map((r) => [r.window_start, r.count]), [[120, 2], [180, 1]]);
  await store.pruneRateLimits(150);
  const left = db.prepare("SELECT window_start FROM rate_limits").all();
  assert.deepEqual(left.map((r) => r.window_start), [180]);
});

test("nonce replay protection and prune", { skip }, async () => {
  const { db, store } = setup();
  const nonce = "n".repeat(20);
  assert.equal(await store.consumeNonce(nonce, 1000, 300), true);
  assert.equal(await store.consumeNonce(nonce, 1100, 300), false);
  // 期限切れ後は再利用可能（別 nonce は常に通る）
  assert.equal(await store.consumeNonce("m".repeat(20), 1000, 300), true);
  assert.equal(await store.consumeNonce(nonce, 2000, 300), true);
  await store.pruneNonces(2100);
  const rows = db.prepare("SELECT nonce, expires_at FROM request_nonces").all();
  assert.equal(rows.length, 1); // m は 1300 期限切れで削除、n は 2300
  assert.equal(rows[0].nonce, nonce);
  assert.equal(rows[0].expires_at, 2300);
});

test("consumeNonce is atomic under concurrent replay", { skip }, async () => {
  const { db, store } = setup();
  const nonce = "c".repeat(20);
  // 旧実装（SELECT→UPSERT の2文）では両方 true になっていた並行呼び出し
  const results = await Promise.all([
    store.consumeNonce(nonce, 1000, 300),
    store.consumeNonce(nonce, 1000, 300),
  ]);
  assert.deepEqual(results.slice().sort(), [false, true]);
  const row = db.prepare(
    "SELECT expires_at FROM request_nonces WHERE nonce = ?").get(nonce);
  assert.equal(row.expires_at, 1300);
});

test("listStatus tolerates corrupt payload_json and unknown conformance", { skip }, async () => {
  const { db, store } = setup();
  await store.upsertAgent("A", sha("tok"), "2026-01-01T00:00:00Z");
  await store.insertStatus({
    agent: "A", reported_at: "2026-01-01T00:00:00Z",
    received_at: "2026-01-01T00:00:01Z", desired_commit: "abc",
    conformance: "unknown",
    payload: { schema: 1, agent: "A", conformance: "unknown" },
  });
  const id2 = await store.insertStatus({
    agent: "A", reported_at: "2026-01-01T00:01:00Z",
    received_at: "2026-01-01T00:01:01Z", desired_commit: "abc",
    conformance: "ok", payload: { schema: 1, agent: "A", conformance: "ok" },
  });
  // 破損行は最新側に置く
  db.prepare("UPDATE status_reports SET payload_json = ? WHERE id = ?")
    .run("{broken json", id2);
  const orig = console.error;
  const logged = [];
  console.error = (...args) => logged.push(args);
  let rows;
  let latest;
  try {
    rows = await store.listStatus("A", 5);
    latest = await store.latestStatus("A");
  } finally {
    console.error = orig;
  }
  assert.equal(rows.length, 2);
  assert.equal(rows[0].id, id2);
  assert.equal(rows[0].payload, null);
  assert.equal(rows[1].payload.agent, "A");
  assert.equal(rows[1].conformance, "unknown");
  assert.equal(latest.id, id2);
  assert.equal(latest.payload, null);
  // listStatus と latestStatus（内部で listStatus）の2回。payload 本文は出さない
  assert.equal(logged.length, 2);
  assert.ok(!String(logged[0]).includes("{broken"));
});
