import test from "node:test";
import assert from "node:assert/strict";
import { validateStatusPayload } from "../src/validate.js";

const base = {
  schema: 1,
  agent: "MacMuse",
  reported_at: "2026-12-26T00:00:00Z",
  desired_commit: "abc123",
  conformance: "ok",
  drifts: [],
  measured: { scripts: [], core_files: [], hooks: [] },
};

test("status payload accepts core_hashes map of sha256/null", () => {
  const sha = "a".repeat(64);
  assert.equal(validateStatusPayload({ ...base, core_hashes: { "USER.md": sha } }), null);
  assert.equal(validateStatusPayload({ ...base, core_hashes: { "MEMORY.md": null } }), null);
  assert.equal(validateStatusPayload(base), null);
});

test("status payload rejects invalid core_hashes", () => {
  assert.match(validateStatusPayload({ ...base, core_hashes: ["x"] }), /core_hashes/);
  assert.match(
    validateStatusPayload({ ...base, core_hashes: { "USER.md": "not-a-hash" } }),
    /core_hashes/,
  );
  assert.match(
    validateStatusPayload({ ...base, core_hashes: { "USER.md": sha256("1") } }),
    /core_hashes/,
  );
});

function sha256(ch) {
  return ch.repeat(63) + "g";
}
