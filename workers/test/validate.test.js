// validate.js / desired.schema.json の上限・同期・disabled core テスト。
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

import { MAX_ITEMS, validateStatusPayload } from "../src/validate.js";

const sha = (text) => createHash("sha256").update(text).digest("hex");

const DESIRED = {
  schema: 2,
  commit: "abc1234",
  dirty: false,
  agent: "TestMuse",
  hooks: [{
    id: "muse-brain-heal", execution: "local", centralized: false,
    poll_sec: 300, script: "heal.sh",
    script_path: "tools-dist/hooks/heal.sh",
    script_sha256: sha("heal"), monitored_by_heartbeat: true,
    wake_summary: "heal",
  }],
  core_files: [
    { key: "AGENTS.md", sha256: sha("agents"), method: "symlink",
      source: "build/AGENTS.md", enabled: true },
    { key: "MEMORY.md", sha256: sha("memory"), method: "copy",
      enabled: false },
  ],
  scripts: [{ path: "tool.sh", sha256: sha("tool v1") }],
};

const STATUS_BASE = {
  schema: 1,
  agent: "TestMuse",
  reported_at: "2026-12-26T00:00:00Z",
  desired_commit: "abc123",
  conformance: "ok",
  drifts: [],
  measured: { scripts: [], core_files: [], hooks: [] },
};

test("status payload accepts optional home_ahead and core size", () => {
  const sha = "a".repeat(64);
  // 旧形式（home_ahead なし・size なし）も受付継続
  assert.equal(validateStatusPayload(STATUS_BASE), null);
  const withAhead = {
    ...STATUS_BASE,
    home_ahead: [{
      kind: "core_file", target: "MEMORY.md", reason: "home_ahead",
      expected_sha256: sha, actual_sha256: sha,
    }],
    measured: {
      scripts: [], hooks: [],
      core_files: [{
        key: "MEMORY.md", exists: true, sha256: sha, size: 1234,
      }],
    },
  };
  assert.equal(validateStatusPayload(withAhead), null);
  assert.equal(validateStatusPayload({
    ...STATUS_BASE,
    measured: {
      scripts: [], hooks: [],
      core_files: [{ key: "MEMORY.md", exists: false, size: null }],
    },
  }), null);
});

test("status payload rejects invalid home_ahead and size", () => {
  assert.match(
    validateStatusPayload({ ...STATUS_BASE, home_ahead: "x" }),
    /home_ahead invalid/,
  );
  assert.match(
    validateStatusPayload({
      ...STATUS_BASE,
      home_ahead: [{ kind: "core_file", target: "MEMORY.md", reason: 1 }],
    }),
    /home_ahead\[\]\.reason invalid/,
  );
  assert.match(
    validateStatusPayload({
      ...STATUS_BASE,
      home_ahead: [{
        kind: "core_file", target: "MEMORY.md", reason: "home_ahead", extra: 1,
      }],
    }),
    /unknown field/,
  );
  assert.match(
    validateStatusPayload({
      ...STATUS_BASE,
      measured: {
        scripts: [], hooks: [],
        core_files: [{ key: "MEMORY.md", exists: true, size: -1 }],
      },
    }),
    /size invalid/,
  );
});

test("desired.schema.json matches generated fields and caps", () => {
  const schema = JSON.parse(readFileSync(
    new URL("../schema/desired.schema.json", import.meta.url), "utf8"));
  assert.equal(schema.additionalProperties, false);
  for (const key of Object.keys(DESIRED)) {
    assert.ok(schema.properties[key], `schema missing ${key}`);
  }
  for (const key of ["hooks", "core_files", "scripts"]) {
    assert.equal(schema.properties[key].maxItems, MAX_ITEMS);
    const itemProps = schema.properties[key].items.properties;
    for (const field of Object.keys(DESIRED[key][0])) {
      assert.ok(itemProps[field], `schema ${key}[] missing ${field}`);
    }
    assert.equal(schema.properties[key].items.additionalProperties, false);
  }
});
