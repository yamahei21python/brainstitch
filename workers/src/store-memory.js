// テスト用インメモリ store。D1 実装（store-d1.js）と同じインターフェース。
//
// store インターフェース:
//   findAgentByTokenHash(hash) -> agent 名 | null
//   listAgents() -> [{agent, created_at, disabled}]
//   upsertAgent(agent, tokenSha256, createdAt)         (発行・rotate)
//   disableAgent(agent) -> bool                        (無効化)
//   getDesired(agent) -> desired object | null        (本番は KV キャッシュ)
//   consumeRateLimit(agent, windowSec, limit, nowEpoch) -> bool
//   consumeNonce(nonce, nowEpoch, ttlSec) -> bool
//   touchAgentActivity(agent, at)
//   insertAdminEvent(event, actor, agent, createdAt)
//   listAdminEvents(limit) -> rows（新しい順）
//   insertStatus(row) -> id
//   insertDriftEvents(statusId, agent, detectedAt, drifts)
//   listStatus(agent|null, limit) -> rows（新しい順）
//   latestStatus(agent) -> row | null
//   insertDriftProposal(row) -> id
// row.payload は status payload 全体（hash とメタデータのみ）。

export function createMemoryStore({ agents = {}, desired = {}, desiredBlobs = {} } = {}) {
  // agents: { agentName: tokenSha256Hex }
  const tokenHashes = new Map(Object.entries(agents));
  const agentCreated = new Map(
    Object.keys(agents).map((name) => [name, "2026-01-01T00:00:00Z"]),
  );
  const disabledAgents = new Set();
  const desiredByAgent = new Map(Object.entries(desired));
  const blobs = new Map(Object.entries(desiredBlobs));
  const rateCounts = new Map();
  const agentActivity = new Map();
  const adminEvents = [];
  const nonces = new Map();
  const statuses = [];
  const driftEvents = [];
  const driftProposals = [];
  let nextStatusId = 1;
  let nextProposalId = 1;

  return {
    _statuses: statuses,
    _driftEvents: driftEvents,
    _driftProposals: driftProposals,

    async findAgentByTokenHash(hash) {
      for (const [agent, stored] of tokenHashes) {
        if (stored === hash && !disabledAgents.has(agent)) return agent;
      }
      return null;
    },
    async listAgents() {
      return [...tokenHashes.keys()].sort().map((agent) => ({
        agent,
        created_at: agentCreated.get(agent) ?? null,
        disabled: disabledAgents.has(agent),
        last_used_at: agentActivity.get(agent) ?? null,
      }));
    },
    async upsertAgent(agent, tokenSha256, createdAt) {
      tokenHashes.set(agent, tokenSha256);
      agentCreated.set(agent, createdAt);
      disabledAgents.delete(agent);
    },
    async disableAgent(agent) {
      if (!tokenHashes.has(agent)) return false;
      disabledAgents.add(agent);
      return true;
    },
    async getDesired(agent) {
      const value = desiredByAgent.get(agent);
      if (value && typeof value === "object" && typeof value.$blob === "string") {
        const blob = blobs.get(value.$blob);
        if (!blob) return null;
        if (typeof blob !== "string") return blob;
        try {
          return JSON.parse(blob);
        } catch {
          return null;
        }
      }
      return value ?? null;
    },
    async consumeRateLimit(agent, windowSec, limit, nowEpoch) {
      const start = Math.floor(nowEpoch / windowSec) * windowSec;
      const key = `${agent}:${start}`;
      const count = (rateCounts.get(key) ?? 0) + 1;
      rateCounts.set(key, count);
      return count <= limit;
    },
    async pruneRateLimits(beforeEpoch) {
      for (const key of [...rateCounts.keys()]) {
        const start = Number.parseInt(key.slice(key.lastIndexOf(":") + 1), 10);
        if (Number.isFinite(start) && start < beforeEpoch) rateCounts.delete(key);
      }
    },
    async touchAgentActivity(agent, at) {
      agentActivity.set(agent, at);
    },
    async insertAdminEvent(event, actor, agent, createdAt) {
      adminEvents.push({
        id: adminEvents.length + 1, event, actor,
        agent: agent ?? null, created_at: createdAt,
      });
    },
    async listAdminEvents(limit) {
      return [...adminEvents].reverse().slice(0, limit);
    },
    async consumeNonce(nonce, nowEpoch, ttlSec) {
      const expires = nonces.get(nonce);
      if (expires !== undefined && expires >= nowEpoch) return false;
      nonces.set(nonce, nowEpoch + ttlSec);
      return true;
    },
    async pruneNonces(beforeEpoch) {
      for (const [nonce, expires] of [...nonces.entries()]) {
        if (expires < beforeEpoch) nonces.delete(nonce);
      }
    },
    async insertStatus(row) {
      const id = nextStatusId++;
      statuses.push({ id, ...row });
      return id;
    },
    async insertDriftEvents(statusId, agent, detectedAt, drifts) {
      for (const d of drifts) {
        driftEvents.push({ status_id: statusId, agent, detected_at: detectedAt, ...d });
      }
    },
    async listStatus(agent, limit) {
      return statuses
        .filter((s) => agent === null || s.agent === agent)
        .slice(-limit)
        .reverse();
    },
    async latestStatus(agent) {
      const rows = await this.listStatus(agent, 1);
      return rows[0] ?? null;
    },
    async insertDriftProposal(row) {
      const id = nextProposalId++;
      driftProposals.push({ id, state: "open", ...row });
      return id;
    },
  };
}
