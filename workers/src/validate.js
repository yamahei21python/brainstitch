// 入力検証と乖離照合の純粋関数。
// status には hash とメタデータのみ。本文系キーは再帰的に拒否する。

import { isAgentName, isSha256 } from "./auth.js";

export const FORBIDDEN_KEYS = new Set([
  "body", "content", "text", "contents", "file_content", "prompt",
]);

export const MAX_STATUS_BYTES = 64 * 1024;
export const MAX_ITEMS = 500;
export const MAX_REASON_CHARS = 500;

export function findForbiddenKey(obj, path = "$") {
  if (Array.isArray(obj)) {
    for (let i = 0; i < obj.length; i++) {
      const hit = findForbiddenKey(obj[i], `${path}[${i}]`);
      if (hit) return hit;
    }
    return null;
  }
  if (obj && typeof obj === "object") {
    for (const [key, value] of Object.entries(obj)) {
      if (FORBIDDEN_KEYS.has(key.toLowerCase())) return `${path}.${key}`;
      const hit = findForbiddenKey(value, `${path}.${key}`);
      if (hit) return hit;
    }
  }
  return null;
}

function isNonEmptyString(v, max = 512) {
  return typeof v === "string" && v.length > 0 && v.length <= max;
}

function validateDrifts(drifts) {
  if (!Array.isArray(drifts) || drifts.length > MAX_ITEMS) return "drifts invalid";
  for (const d of drifts) {
    if (!d || typeof d !== "object") return "drifts[] invalid";
    if (!isNonEmptyString(d.kind, 64) || !isNonEmptyString(d.target, 512)) {
      return "drifts[].kind/target invalid";
    }
    if (!isNonEmptyString(d.reason, 128)) return "drifts[].reason invalid";
    for (const k of ["expected_sha256", "actual_sha256"]) {
      if (d[k] !== null && d[k] !== undefined && !isSha256(d[k])) {
        return `drifts[].${k} invalid`;
      }
    }
  }
  return null;
}

function validateMeasured(measured) {
  if (!measured || typeof measured !== "object") return "measured missing";
  for (const key of ["scripts", "core_files", "hooks"]) {
    if (!Array.isArray(measured[key]) || measured[key].length > MAX_ITEMS) {
      return `measured.${key} invalid`;
    }
  }
  for (const s of measured.scripts) {
    if (!isNonEmptyString(s?.path)) return "measured.scripts[].path invalid";
    if (s.sha256 !== null && s.sha256 !== undefined && !isSha256(s.sha256)) {
      return "measured.scripts[].sha256 invalid";
    }
  }
  for (const c of measured.core_files) {
    if (!isNonEmptyString(c?.key)) return "measured.core_files[].key invalid";
    if (c.sha256 !== null && c.sha256 !== undefined && !isSha256(c.sha256)) {
      return "measured.core_files[].sha256 invalid";
    }
  }
  for (const h of measured.hooks) {
    if (!isNonEmptyString(h?.id, 128)) return "measured.hooks[].id invalid";
    if (h.script_sha256 !== null && h.script_sha256 !== undefined
        && !isSha256(h.script_sha256)) {
      return "measured.hooks[].script_sha256 invalid";
    }
  }
  return null;
}

/** POST /v1/status の payload 検証。問題なければ null、あれば理由文字列。 */
export function validateStatusPayload(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return "payload must be an object";
  }
  const forbidden = findForbiddenKey(payload);
  if (forbidden) return `forbidden key: ${forbidden}`;
  if (payload.schema !== 1) return "schema must be 1";
  if (!isAgentName(payload.agent)) return "agent invalid";
  if (!isNonEmptyString(payload.reported_at, 64)) return "reported_at invalid";
  if (!isNonEmptyString(payload.desired_commit, 128)) return "desired_commit invalid";
  if (!["ok", "drift"].includes(payload.conformance)) return "conformance invalid";
  return validateDrifts(payload.drifts ?? []) ?? validateMeasured(payload.measured);
}

/** POST /v1/drift-proposal の payload 検証。 */
export function validateDriftProposal(payload) {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return "payload must be an object";
  }
  const forbidden = findForbiddenKey(payload);
  if (forbidden) return `forbidden key: ${forbidden}`;
  if (!isAgentName(payload.agent)) return "agent invalid";
  if (!isNonEmptyString(payload.kind, 64)) return "kind invalid";
  if (!isNonEmptyString(payload.target, 512)) return "target invalid";
  if (payload.proposed_sha256 !== null && payload.proposed_sha256 !== undefined
      && !isSha256(payload.proposed_sha256)) {
    return "proposed_sha256 invalid";
  }
  if (payload.reason !== undefined
      && (typeof payload.reason !== "string"
          || payload.reason.length > MAX_REASON_CHARS)) {
    return "reason invalid";
  }
  return null;
}

function isLegacyCoreKey(key) {
  return key.startsWith("build/") || key.startsWith("agents/")
    || key === "ownership.yaml"
    || (key.startsWith("config/") && key !== "config/skills.yaml");
}

/** desired JSON（schema:1、生成側は GHA）の最低限の形検証。 */
export function validateDesired(desired) {
  if (!desired || typeof desired !== "object") return "desired must be an object";
  if (![1, 2].includes(desired.schema)) return "desired.schema must be 1 or 2";
  if (!isAgentName(desired.agent)) return "desired.agent invalid";
  if (!isNonEmptyString(desired.commit, 128)) return "desired.commit invalid";
  for (const key of ["hooks", "core_files", "scripts"]) {
    if (!Array.isArray(desired[key])) return `desired.${key} must be a list`;
  }
  const seen = { hooks: new Set(), core_files: new Set(), scripts: new Set() };
  for (const hook of desired.hooks) {
    if (!hook || typeof hook !== "object") return "desired.hooks[] invalid";
    if (!isNonEmptyString(hook.id, 128)) return "desired.hooks[].id missing";
    if (seen.hooks.has(hook.id)) return `desired.hooks duplicate id: ${hook.id}`;
    seen.hooks.add(hook.id);
    if (!Number.isInteger(hook.poll_sec) || hook.poll_sec <= 0) {
      return `desired.hooks[${hook.id}].poll_sec invalid`;
    }
    if (!isSha256(hook.script_sha256)) {
      return `desired.hooks[${hook.id}].script_sha256 invalid`;
    }
  }
  for (const core of desired.core_files) {
    if (!core || typeof core !== "object") return "desired.core_files[] invalid";
    if (!isNonEmptyString(core.key)) return "desired.core_files[].key missing";
    if (isLegacyCoreKey(core.key)) {
      return `desired.core_files legacy key: ${core.key}`;
    }
    if (seen.core_files.has(core.key)) {
      return `desired.core_files duplicate key: ${core.key}`;
    }
    seen.core_files.add(core.key);
    if (!isSha256(core.sha256)) {
      return `desired.core_files[${core.key}].sha256 invalid`;
    }
    if (!["symlink", "copy", "hot"].includes(core.method)) {
      return `desired.core_files[${core.key}].method invalid`;
    }
  }
  for (const script of desired.scripts) {
    if (!script || typeof script !== "object") return "desired.scripts[] invalid";
    if (!isNonEmptyString(script.path)) return "desired.scripts[].path missing";
    if (seen.scripts.has(script.path)) {
      return `desired.scripts duplicate path: ${script.path}`;
    }
    seen.scripts.add(script.path);
    if (!isSha256(script.sha256)) {
      return `desired.scripts[${script.path}].sha256 invalid`;
    }
  }
  return null;
}

/**
 * desired と最新 status の measured を照合して乖離を再計算する
 * （クライアント申告を鵜呑みにしないサーバ側照合。check_conformance 用）。
 */
export function checkConformance(desired, measured) {
  const drifts = [];
  const add = (kind, target, reason, expected = null, actual = null) =>
    drifts.push({ kind, target, reason, expected_sha256: expected, actual_sha256: actual });

  const scripts = new Map((measured?.scripts ?? []).map((s) => [s.path, s]));
  for (const script of desired.scripts) {
    const m = scripts.get(script.path);
    if (!m || !m.exists) add("script", script.path, "missing", script.sha256, null);
    else if (m.sha256 !== script.sha256) {
      add("script", script.path, "hash_mismatch", script.sha256, m.sha256 ?? null);
    }
  }

  const cores = new Map((measured?.core_files ?? []).map((c) => [c.key, c]));
  for (const core of desired.core_files) {
    const m = cores.get(core.key);
    if (!m || !m.exists) add("core_file", core.key, "missing", core.sha256, null);
    else if (m.sha256 !== core.sha256) {
      add("core_file", core.key, "hash_mismatch", core.sha256, m.sha256 ?? null);
    }
  }

  const hooks = new Map((measured?.hooks ?? []).map((h) => [h.id, h]));
  for (const hook of desired.hooks) {
    const m = hooks.get(hook.id);
    if (!m || !m.script_exists) {
      add("hook", hook.id, "script_missing", hook.script_sha256, null);
    } else if (m.script_sha256 !== hook.script_sha256) {
      add("hook", hook.id, "script_hash_mismatch",
          hook.script_sha256, m.script_sha256 ?? null);
    }
    if (m?.registered === false) add("hook", hook.id, "not_registered");
    else if (m?.registered === true) {
      if (m.enabled === false) add("hook", hook.id, "disabled");
      if (Number.isInteger(m.poll_sec) && m.poll_sec !== hook.poll_sec) {
        add("hook", hook.id, "poll_mismatch");
      }
    }
  }

  return { conformance: drifts.length === 0 ? "ok" : "drift", drifts };
}
