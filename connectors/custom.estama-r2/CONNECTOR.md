# Estama R2

- `custom.estama-r2` is the Bearer credential for the estama-r2 gateway Worker at `https://estama-r2.example-user21python.workers.dev`. The Worker checks the token against its `GATEWAY_TOKEN` secret and maps URL paths to objects in the R2 bucket `estama-tracker` through its `DB` binding.

- The client is `storage.py` in the estama-tracker repo (deployed at `~/workspace/estama-vm/storage.py`). Its gateway helpers are `_gw_put`, `_gw_head`, `_gw_verify`, `_gw_delete` and `_gw_http` in the Worker gateway backend section. Do not hand-roll requests when those helpers fit.

- The gateway is the production storage backend since 2026-11-05. `~/workspace/estama-vm/storage.json` selects it with backend `gateway` and gateway_base `https://estama-r2.example-user21python.workers.dev`.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "estama-r2",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["estama-r2.example-user21python.workers.dev"]
}
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- The Worker's `GATEWAY_TOKEN` secret and this credential must always hold the same value. Rotate by setting both sides to the new value, the Worker secret in the Cloudflare dashboard and this credential through a reconnect registration. A mismatch shows up as 401 from the Worker.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Gateway operations (verified live 2026-11-05)

- Call the storage helpers with the production venv python from `~/workspace/estama-vm`. A `.db` key is stored gzip-compressed under a `.db.gz` object name with a deterministic payload (mtime 0).

```text
./venv/bin/python -c "import storage; print(storage._gw_head('estama.db'))"
```

- `_gw_head` returns the object size from the Worker's `X-Object-Size` header and the R2 ETag with quotes stripped. `_gw_verify` proves content by comparing the ETag with the MD5 of the payload that `_gw_payload` builds.

- A full client smoke passed on 2026-11-05: PUT, HEAD size and ETag match, verify true, GET byte-identical, DELETE then HEAD missing. The first production checkpoint through the gateway also passed, uploading estama.db at 21,052,649 stored bytes.

## Limits

- Requests from Python must send a descriptive User-Agent. Cloudflare's edge rejects the default Python-urllib agent with 403 error 1010 before the Worker runs. `storage.py` sends `estama-tracker/1.0` since PR #18.

- Raw database uploads above the Workers 100 MB request limit are rejected. The client always sends the gzip payload, about 20 MB, never the raw database.

- There is no list operation yet. `storage_list` has no gateway branch, so archive retention stays off under this backend.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
