# Cloudflare

- `custom.cloudflare` connects Muse to the Cloudflare API (api.cloudflare.com, v4). It authenticates with the registered API token and calls only `api.cloudflare.com`.

- The token is the user's `estama-r2-admin` token, created 2026-11-05 with exactly three account permissions: Workers Scripts Edit, Workers R2 Storage Edit, and Account Settings Read. It is scoped to his account only and has no expiration.

- The account id is `b5bd202c1b736c3a09527babe2f6307c` (name `[REDACTED:personal-email]'s Account`).

- Helpers live in `~/workspace/custom-connectors/custom.cloudflare/bin/`. `cloudflare_api.py` runs one raw API call and prints the JSON result with its HTTP status.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "cloudflare",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.cloudflare.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.cloudflare/bin/cloudflare_api.py api GET /accounts
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Read account, buckets and Workers (verified 2026-11-05)

- List the account, its R2 buckets and its Worker scripts. All three reads returned 200 with the token above:

```text
python3 ~/workspace/custom-connectors/custom.cloudflare/bin/cloudflare_api.py api GET /accounts
python3 ~/workspace/custom-connectors/custom.cloudflare/bin/cloudflare_api.py api GET /accounts/b5bd202c1b736c3a09527babe2f6307c/r2/buckets
python3 ~/workspace/custom-connectors/custom.cloudflare/bin/cloudflare_api.py api GET /accounts/b5bd202c1b736c3a09527babe2f6307c/workers/scripts
```

- Verified state at setup: R2 buckets are `estama-tracker` and `meti-podcast`. The only Worker script is `estama-r2`.

- Read one Worker's settings to check its bindings:

```text
python3 ~/workspace/custom-connectors/custom.cloudflare/bin/cloudflare_api.py api GET /accounts/b5bd202c1b736c3a09527babe2f6307c/workers/scripts/estama-r2/settings
```

## Deploy the estama-r2 gateway Worker (verified 2026-11-05)

- Upload the gateway code and its R2 binding with a multipart PUT to the script endpoint. The metadata sets main_module `gateway-worker.js`, an r2_bucket binding named `DB` for bucket `estama-tracker`, and compatibility_date `2026-11-01`.

```text
PUT /accounts/b5bd202c1b736c3a09527babe2f6307c/workers/scripts/estama-r2
```

- The deploy returned 200 with success true. The settings read then showed the `DB` binding to `estama-tracker`.

- The gateway code lives in the estama-tracker repo at `cloudflare/gateway-worker.js`. An unauthenticated request to `https://estama-r2.example-user21python.workers.dev/` returns 401, because the Worker fails closed while its `GATEWAY_TOKEN` secret is unset.

## Recover from errors

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The token cannot manage DNS, zones or other accounts. Anything outside Workers, R2 and account reads needs a new token scope from the user.

- Worker secrets such as `GATEWAY_TOKEN` are set by the user in the dashboard. Never route a secret value through a helper or a command argument.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
