// 本番 store: 書込は D1、desired は KV キャッシュのみ（無料枠前提）。
// desired の投入は GHA 側が KV key `desired:<agent>` へ JSON を put する。

export function createD1Store(env) {
  const db = env.DB;
  const kv = env.DESIRED_KV;

  return {
    async findAgentByTokenHash(hash) {
      const row = await db
        .prepare("SELECT agent FROM agents WHERE token_sha256 = ? AND disabled = 0")
        .bind(hash)
        .first();
      return row?.agent ?? null;
    },

    async listAgents() {
      const { results } = await db
        .prepare(
          `SELECT a.agent, a.created_at, a.disabled, act.last_used_at
             FROM agents a
             LEFT JOIN agent_activity act ON act.agent = a.agent
            ORDER BY a.agent`,
        )
        .all();
      return results.map((r) => ({
        agent: r.agent,
        created_at: r.created_at,
        disabled: Boolean(r.disabled),
        last_used_at: r.last_used_at ?? null,
      }));
    },

    async upsertAgent(agent, tokenSha256, createdAt) {
      await db
        .prepare(
          `INSERT INTO agents (agent, token_sha256, created_at, disabled)
             VALUES (?, ?, ?, 0)
           ON CONFLICT(agent) DO UPDATE SET
             token_sha256 = excluded.token_sha256,
             created_at = excluded.created_at,
             disabled = 0`,
        )
        .bind(agent, tokenSha256, createdAt)
        .run();
    },

    async disableAgent(agent) {
      const result = await db
        .prepare("UPDATE agents SET disabled = 1 WHERE agent = ?")
        .bind(agent)
        .run();
      return (result.meta?.changes ?? 0) > 0;
    },

    async touchAgentActivity(agent, at) {
      await db
        .prepare(
          `INSERT INTO agent_activity (agent, last_used_at)
             VALUES (?, ?)
           ON CONFLICT(agent) DO UPDATE SET
             last_used_at = excluded.last_used_at`,
        )
        .bind(agent, at)
        .run();
    },

    async insertAdminEvent(event, actor, agent, createdAt) {
      await db
        .prepare(
          `INSERT INTO admin_events (event, actor, agent, created_at)
             VALUES (?, ?, ?, ?)`,
        )
        .bind(event, actor, agent ?? null, createdAt)
        .run();
    },

    async listAdminEvents(limit) {
      const { results } = await db
        .prepare(
          `SELECT id, event, actor, agent, created_at
             FROM admin_events ORDER BY id DESC LIMIT ?`,
        )
        .bind(limit)
        .all();
      return results.map((r) => ({
        id: r.id, event: r.event, actor: r.actor,
        agent: r.agent ?? null, created_at: r.created_at,
      }));
    },

    async consumeNonce(nonce, nowEpoch, ttlSec) {
      // 判定と更新を1文で原子的に行う（SELECT→UPSERT の競合で同じ
      // nonce が2回とも通るのを防ぐ）。changes=1 の1回だけが勝者。
      const result = await db
        .prepare(
          `INSERT INTO request_nonces (nonce, expires_at) VALUES (?, ?)
           ON CONFLICT(nonce) DO UPDATE SET expires_at = excluded.expires_at
           WHERE request_nonces.expires_at < ?`,
        )
        .bind(nonce, nowEpoch + ttlSec, nowEpoch)
        .run();
      return (result.meta?.changes ?? 0) === 1;
    },

    async pruneNonces(beforeEpoch) {
      await db
        .prepare("DELETE FROM request_nonces WHERE expires_at < ?")
        .bind(beforeEpoch)
        .run();
    },

    async getDesired(agent) {
      if (!kv) return null;
      const text = await kv.get(`desired:${agent}`);
      if (!text) return null;
      let parsed;
      try {
        parsed = JSON.parse(text);
      } catch {
        return null;
      }
      // content-addressable blob ポインタ {"$blob":"<sha256>"} を解決する
      if (parsed && typeof parsed === "object"
          && typeof parsed.$blob === "string"
          && /^[0-9a-f]{64}$/.test(parsed.$blob)) {
        const blobText = await kv.get(`desired-blob:${parsed.$blob}`);
        if (!blobText) return null;
        try {
          return JSON.parse(blobText);
        } catch {
          return null;
        }
      }
      return parsed;
    },

    async consumeRateLimit(agent, windowSec, limit, nowEpoch) {
      const start = Math.floor(nowEpoch / windowSec) * windowSec;
      await db
        .prepare(
          `INSERT OR IGNORE INTO rate_limits (agent, window_start, count)
             VALUES (?, ?, 0)`,
        )
        .bind(agent, start)
        .run();
      const row = await db
        .prepare(
          `UPDATE rate_limits SET count = count + 1
             WHERE agent = ? AND window_start = ? AND count < ?
             RETURNING count`,
        )
        .bind(agent, start, limit)
        .first();
      return Boolean(row);
    },

    async pruneRateLimits(beforeEpoch) {
      await db
        .prepare("DELETE FROM rate_limits WHERE window_start < ?")
        .bind(beforeEpoch)
        .run();
    },

    async insertStatus(row) {
      const result = await db
        .prepare(
          `INSERT INTO status_reports
             (agent, reported_at, received_at, desired_commit, conformance, payload_json)
           VALUES (?, ?, ?, ?, ?, ?)`,
        )
        .bind(row.agent, row.reported_at, row.received_at,
              row.desired_commit, row.conformance, JSON.stringify(row.payload))
        .run();
      return result.meta.last_row_id;
    },

    async insertDriftEvents(statusId, agent, detectedAt, drifts) {
      if (drifts.length === 0) return;
      const stmt = db.prepare(
        `INSERT INTO drift_events
           (status_id, agent, detected_at, kind, target, reason,
            expected_sha256, actual_sha256)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
      );
      await db.batch(drifts.map((d) => stmt.bind(
        statusId, agent, detectedAt, d.kind, d.target, d.reason,
        d.expected_sha256 ?? null, d.actual_sha256 ?? null,
      )));
    },

    async listStatus(agent, limit) {
      const query = agent === null
        ? db.prepare(
            `SELECT id, agent, reported_at, received_at, desired_commit,
                    conformance, payload_json
               FROM status_reports ORDER BY id DESC LIMIT ?`).bind(limit)
        : db.prepare(
            `SELECT id, agent, reported_at, received_at, desired_commit,
                    conformance, payload_json
               FROM status_reports WHERE agent = ? ORDER BY id DESC LIMIT ?`)
            .bind(agent, limit);
      const { results } = await query.all();
      return results.map((r) => {
        let payload = null;
        try {
          payload = JSON.parse(r.payload_json);
        } catch (err) {
          // 破損・旧形式の1行で履歴・latestStatus 全体を 500 にしない
          // （payload は null で返し、ログには stack だけを出す）。
          console.error(
            "store-d1.listStatus: invalid payload_json",
            err instanceof Error ? err.stack : String(err),
          );
        }
        return {
          id: r.id,
          agent: r.agent,
          reported_at: r.reported_at,
          received_at: r.received_at,
          desired_commit: r.desired_commit,
          conformance: r.conformance,
          payload,
        };
      });
    },

    async latestStatus(agent) {
      const rows = await this.listStatus(agent, 1);
      return rows[0] ?? null;
    },

    async insertDriftProposal(row) {
      const result = await db
        .prepare(
          `INSERT INTO drift_proposals
             (agent, created_at, kind, target, proposed_sha256, reason, state)
           VALUES (?, ?, ?, ?, ?, ?, 'open')`,
        )
        .bind(row.agent, row.created_at, row.kind, row.target,
              row.proposed_sha256 ?? null, row.reason ?? null)
        .run();
      return result.meta.last_row_id;
    },
  };
}
