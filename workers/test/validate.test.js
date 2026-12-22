// validate.js / desired.schema.json の上限・同期・disabled core テスト。
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

import {
  MAX_ITEMS, checkConformance, validateDesired,
} from "../src/validate.js";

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

test("validateDesired rejects oversized arrays", () => {
  assert.equal(validateDesired(DESIRED), null);
  for (const key of ["hooks", "core_files", "scripts"]) {
    const big = JSON.parse(JSON.stringify(DESIRED));
    const item = big[key][0];
    const idField = { hooks: "id", core_files: "key", scripts: "path" }[key];
    big[key] = Array.from({ length: MAX_ITEMS + 1 }, (_, i) => ({
      ...item, [idField]: `${item[idField]}-${i}`,
    }));
    assert.match(validateDesired(big), new RegExp(`${key}.*at most`));
  }
});

test("checkConformance ignores enabled:false core files", () => {
  const measured = {
    scripts: [{ path: "tool.sh", exists: true, sha256: sha("tool v1") }],
    core_files: [
      { key: "AGENTS.md", exists: true, sha256: sha("agents") },
      // disabled core は home 側が違っても drift にしない
      { key: "MEMORY.md", exists: true, sha256: sha("local memory") },
    ],
    hooks: [{
      id: "muse-brain-heal", script_exists: true,
      script_sha256: sha("heal"), registered: true, poll_sec: 300,
      enabled: true,
    }],
  };
  const result = checkConformance(DESIRED, measured);
  assert.equal(result.conformance, "ok");
  assert.deepEqual(result.drifts, []);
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
