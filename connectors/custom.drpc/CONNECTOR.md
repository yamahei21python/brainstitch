# dRPC

- `custom.drpc` connects Muse to dRPC's keyed JSON-RPC endpoints at `lb.drpc.live`. It authenticates with the registered `api_key` credential, which the provider reads as the last URL path segment: `https://lb.drpc.live/<network>/<key>`. The registered placement is the Base path `/base/{}`.

- The account is the dedicated account `user@example.com`, registered 2026-11-03 (Free Plan, "Personal team"); the console login is saved in the Secure Vault (email + password sign-in; Google sign-in hit a phone-verification wall). The credential is the API key named "muse" in the dashboard.

- Helpers live in `~/workspace/custom-connectors/custom.drpc/bin/`. `drpc_rpc.py` issues one JSON-RPC call against Base, or against another network with the same key.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "drpc",
  "auth_scheme": "api_key",
  "placement": "url_path_segment:/base/{}",
  "api_hosts": ["lb.drpc.live"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.drpc/bin/drpc_rpc.py call eth_chainId
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat. Because the key travels in the URL path, do not print full request URLs either.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Make a JSON-RPC call

- Issue one JSON-RPC method call. The first form targets Base; the second targets another network by its dRPC network slug with the same key. Each command prints a JSON object with `status` and `body`. Verified 2026-11-03 on Base: `eth_chainId` returned 200 with `result: "0x2105"` and `eth_blockNumber` returned 200 with a live block.

```text
python3 ~/workspace/custom-connectors/custom.drpc/bin/drpc_rpc.py call eth_chainId
python3 ~/workspace/custom-connectors/custom.drpc/bin/drpc_rpc.py call eth_getBalance '["0x2E10aB49A792c2c46E9a3c10aEFe7e82C3Bd86D0", "latest"]'
python3 ~/workspace/custom-connectors/custom.drpc/bin/drpc_rpc.py call-net ethereum eth_chainId
```

## Recover from errors

- A JSON-RPC error body with an HTTP 200 means the request reached dRPC and the method or parameters were rejected; read the error before retrying.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Only the Base path is the registered placement and only Base calls are verified. Other networks use the same key under a different path segment and are untested until run.

- The free plan's monthly compute-unit allowance (210M per the service survey record) has not been re-measured against the live dashboard. Treat the figure as the survey's record. Some methods are paid-tier only per the provider's docs (for example `eth_getLogs` on Base was listed as paid-tier in the docs crawl).

- WebSocket endpoints exist per network but are not wrapped by the helper and are untested.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
