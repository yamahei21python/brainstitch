# Tailscale Admin

- `custom.tailscale-admin` connects Muse to the Tailscale Admin API. It authenticates with the registered `api_key` credential and calls only `api.tailscale.com`.

- The helper is `~/workspace/custom-connectors/custom.tailscale-admin/bin/tailscale_api.py`. It takes a method, an API path, and an optional JSON file for the request body, and prints the status code then the response body.

- The API access token was created by the user in the admin console with a short expiry on 2026-12-19. Expect it to expire, and ask the user to create a new one and reconnect when calls return 401.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "tailscale-admin",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.tailscale.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.tailscale-admin/bin/tailscale_api.py GET /api/v2/tailnet/-/devices
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List devices

- This read lists the tailnet devices with addresses, names and last seen times. The tailnet segment `-` means the default tailnet and worked on 2026-12-19.

```text
python3 ~/workspace/custom-connectors/custom.tailscale-admin/bin/tailscale_api.py GET /api/v2/tailnet/-/devices
```

## Read and update the ACL policy

- This read returns the current policy file as JSON with `grants` and `tests`.

```text
python3 ~/workspace/custom-connectors/custom.tailscale-admin/bin/tailscale_api.py GET /api/v2/tailnet/-/acl
```

- Validate a new policy file before applying it. A valid policy returns 200 with an empty object.

```text
python3 ~/workspace/custom-connectors/custom.tailscale-admin/bin/tailscale_api.py POST /api/v2/tailnet/-/acl/validate /tmp/acl-new.json
```

- Apply the policy by posting the full file. This replaces the whole policy, so start from the current file and change only what is needed. Verified on 2026-12-19 by adding the Raspberry Pi address to the example-agent grant, after which SSH from the VM to the Pi worked.

```text
python3 ~/workspace/custom-connectors/custom.tailscale-admin/bin/tailscale_api.py POST /api/v2/tailnet/-/acl /tmp/acl-new.json
```

## Recover from errors

- A 401 usually means the short lived API access token expired. Ask the user to generate a new token in the admin console under Settings, then Keys, then API access tokens, and reconnect.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The token grants broad tailnet administration while it is valid. Keep changes minimal and validate first.

- Only device listing and ACL read, validate and update are verified. Other endpoints are untested.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
