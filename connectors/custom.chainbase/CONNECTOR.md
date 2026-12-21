# Chainbase

- `custom.chainbase` connects Muse to the Chainbase Web3 API at `api.chainbase.online`. It authenticates with the registered `api_key` credential, which the provider reads as the `x-api-key` header.

- The account is the dedicated account `user@example.com` (username Kenta), registered 2026-11-03 with email + password; the console login is saved in the Secure Vault. The credential is the API key of the console project named "muse".

- Helpers live in `~/workspace/custom-connectors/custom.chainbase/bin/`. `chainbase_api.py` reads an address's native balance and ERC20 tokens and can issue an arbitrary GET against the v1 API.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "chainbase",
  "auth_scheme": "api_key",
  "placement": "custom_header:x-api-key",
  "api_hosts": ["api.chainbase.online"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.chainbase/bin/chainbase_api.py balance 8453 0x2E10aB49A792c2c46E9a3c10aEFe7e82C3Bd86D0
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match. On this host a 403 can also be Cloudflare Error 1010 (browser signature banned): that means the transport signature was rejected, not the key — see Limits.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Read an address balance and tokens

- Read the native token balance and the ERC20 tokens owned by an address on a chain. `chain_id` is Chainbase's chain parameter (8453 = Base). Each command prints a JSON object with `status` and `body`; a successful body has `code: 0` and `message: "ok"`. Verified 2026-11-03: balance returned 200 with `data: "0x0"` and tokens returned 200 with `count: 0` for the empty test wallet on Base.

```text
python3 ~/workspace/custom-connectors/custom.chainbase/bin/chainbase_api.py balance 8453 0x2E10aB49A792c2c46E9a3c10aEFe7e82C3Bd86D0
python3 ~/workspace/custom-connectors/custom.chainbase/bin/chainbase_api.py tokens 8453 0x2E10aB49A792c2c46E9a3c10aEFe7e82C3Bd86D0
python3 ~/workspace/custom-connectors/custom.chainbase/bin/chainbase_api.py get /v1/<path> key=value ...
```

## Recover from errors

- A 403 with Cloudflare Error 1010 means the request signature was blocked at the edge. The helper's curl transport with a browser User-Agent passes; do not switch it back to a bare HTTP library default.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Transport is curl with a browser User-Agent only. Verified 2026-11-03: Python urllib's default signature gets a 403 Error 1010 from this host even before key validity matters.

- The free plan's monthly credit allowance (200,000 per the service survey record) has not been re-measured against the live console. Treat the figure as the survey's record.

- Only the two read commands above are wrapped and verified. Other v1 endpoints (NFT, token metadata and price, ENS, address labels) go through the `get` passthrough and are untested until run.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
