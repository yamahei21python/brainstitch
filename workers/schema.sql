-- muse-brain 中央実行基盤 D1 スキーマ（無料枠前提）。
-- 書込は D1 のみ。desired は KV キャッシュ（key: desired:<agent>）に置く。
-- status には hash とメタデータのみを保存する（本文禁止、API 側で検証）。
-- トークンは sha256 hash のみ保存する（平文はどこにも置かない）。
--
-- 適用例（実デプロイ時に coordinator が実行）:
--   wrangler d1 execute muse-brain-sync --remote --file=workers/schema.sql
-- agent 登録例（hash は手元で計算し、平文トークンは agent.env 側だけに置く）:
--   INSERT INTO agents (agent, token_sha256, created_at)
--   VALUES ('example-agent', '<sha256 hex>', '2026-12-21T00:00:00Z');

CREATE TABLE IF NOT EXISTS agents (
  agent        TEXT PRIMARY KEY,
  token_sha256 TEXT NOT NULL UNIQUE,
  created_at   TEXT NOT NULL,
  disabled     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS status_reports (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  agent          TEXT NOT NULL REFERENCES agents(agent),
  reported_at    TEXT NOT NULL,
  received_at    TEXT NOT NULL,
  desired_commit TEXT NOT NULL,
  conformance    TEXT NOT NULL CHECK (conformance IN ('ok', 'drift', 'unknown')),
  -- conformance はサーバ側で desired と measured を再照合した値。
  -- desired を取得できない/壊れている場合は 'unknown'（クライアント申告は採用しない）。
  payload_json   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_status_agent_id
  ON status_reports (agent, id DESC);

CREATE TABLE IF NOT EXISTS drift_events (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  status_id       INTEGER NOT NULL REFERENCES status_reports(id),
  agent           TEXT NOT NULL,
  detected_at     TEXT NOT NULL,
  kind            TEXT NOT NULL,
  target          TEXT NOT NULL,
  reason          TEXT NOT NULL,
  expected_sha256 TEXT,
  actual_sha256   TEXT
);
CREATE INDEX IF NOT EXISTS idx_drift_agent_time
  ON drift_events (agent, detected_at DESC);

CREATE TABLE IF NOT EXISTS drift_proposals (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  agent           TEXT NOT NULL,
  created_at      TEXT NOT NULL,
  kind            TEXT NOT NULL,
  target          TEXT NOT NULL,
  proposed_sha256 TEXT,
  reason          TEXT,
  state           TEXT NOT NULL DEFAULT 'open'
                    CHECK (state IN ('open', 'accepted', 'rejected', 'superseded'))
);
CREATE INDEX IF NOT EXISTS idx_proposals_state
  ON drift_proposals (state, id DESC);

CREATE TABLE IF NOT EXISTS rate_limits (
  agent        TEXT NOT NULL,
  window_start INTEGER NOT NULL,
  count        INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (agent, window_start)
);

CREATE TABLE IF NOT EXISTS admin_events (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  event      TEXT NOT NULL,
  actor      TEXT NOT NULL,
  agent      TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_activity (
  agent        TEXT PRIMARY KEY,
  last_used_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS request_nonces (
  nonce      TEXT PRIMARY KEY,
  expires_at INTEGER NOT NULL
);
