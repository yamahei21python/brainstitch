# Envio

- `custom.envio` connects Muse to Envio HyperSync through its registered API token. Auth: `Authorization: Bearer` header; the runtime swaps the real token in only on approved requests to the registered hosts. Muse never sees the token value.
- Registered host: `base.hypersync.xyz` (HyperSync for Base). Other networks use their own `<network>.hypersync.xyz` hosts and are NOT registered yet.
- Helper: `~/workspace/custom-connectors/custom.envio/bin/envio_hypersync.py`
  - `python3 envio_hypersync.py height` — GET /height: current indexed block height for Base.
  - `python3 envio_hypersync.py query <query.json>` — POST /query with a HyperSync query JSON (field selection, from/to block etc.).
- Status: VERIFIED WORKING 2026-11-02 19:35 JST — GET /height returned HTTP 200 with height 53,413,207 (live Base height). First call took ~26s (approval wait); retry once on timeout before judging.
