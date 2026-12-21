// テスト用インメモリ store。D1 実装（store-d1.js）と同じインターフェース。
//
// store インターフェース:
//   findAgentByTokenHash(hash) -> agent 名 | null
//   listAgents() -> [{agent, created_at, disabled}]
//   upsertAgent(agent, tokenSha256, createdAt)         (発行・rotate)
//   disableAgent(agent) -> bool                        (無効化)
//   getDesired(agent) -> desired object | null        (本番は KV キャッシュ)
//   insertStatus(row) -> id
//   insertDriftEvents(statusId, agent, detectedAt, drifts)
//   listStatus(agent|null, limit) -> rows（新しい順）
//   latestStatus(agent) -> row | null
//   insertDriftProposal(row) -> id
// row.payload は status payload 全体（hash とメタデータのみ）。

export function createMemoryStore({ agents = {}, desired = {} } = {}) {
  // agents: { agentName: tokenSha256Hex }
  const tokenHashes = new Map(Object.entries(agents));
  const agentCreated = new Map(
    Object.keys(agents).map((name) => [name, "2026-01-01T00:00:00Z"]),
  );
  const disabledAgents = new Set();
  const desiredByAgent = new Map(Object.entries(desired));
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
      return desiredByAgent.get(agent) ?? null;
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
