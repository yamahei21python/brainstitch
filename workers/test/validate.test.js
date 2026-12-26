// validate.js / desired.schema.json の上限・同期・disabled core テスト。
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

import { MAX_ITEMS } from "../src/validate.js";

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
