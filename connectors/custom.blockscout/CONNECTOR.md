# Blockscout

- `custom.blockscout` connects Muse to the Blockscout Base instance REST API at `base.blockscout.com`. It authenticates with the registered `api_key` credential, which the provider reads as the `apikey` query parameter.

- The account is the dedicated account `user@example.com`. The user signed in to base.blockscout.com with the email code flow and to the Pro API developer portal dev.blockscout.com with Google sign-in, both on 2026-11-03.

- Helpers live in `~/workspace/custom-connectors/custom.blockscout/bin/`. `blockscout_api.py` reads stats, blocks, addresses and transactions, and can issue an arbitrary GET against the v2 API.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "blockscout",
  "auth_scheme": "api_key",
  "placement": "query_param:apikey",
  "api_hosts": ["base.blockscout.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.blockscout/bin/blockscout_api.py stats
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Read chain data

- Read the instance statistics, one block, one address or one transaction. Every command prints a JSON object with `status` and `body`.

```text
python3 ~/workspace/custom-connectors/custom.blockscout/bin/blockscout_api.py stats
python3 ~/workspace/custom-connectors/custom.blockscout/bin/blockscout_api.py block <block_number>
python3 ~/workspace/custom-connectors/custom.blockscout/bin/blockscout_api.py address <0x_address>
python3 ~/workspace/custom-connectors/custom.blockscout/bin/blockscout_api.py tx <0x_tx_hash>
python3 ~/workspace/custom-connectors/custom.blockscout/bin/blockscout_api.py get /api/v2/<path> key=value ...
```

- The helper sends requests with curl and retries three times. urllib through this environment's proxy truncates or drops responses on this host, so do not switch the transport back to urllib.

## Recover from errors

- A 403 whose body is a Cloudflare "Just a moment..." page means the bot check on this VM's egress blocked the request before authentication. Keyless requests get the same 403, so the wall is independent of the credential. Stop and report it instead of retrying or reconnecting the credential.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Live verification from this VM is blocked as of 2026-11-03. The credential is stored and the helper is built, but no authenticated call has passed the Cloudflare bot check from this egress yet, so every operation above is untested end to end.

- The connector covers only the Base instance host `base.blockscout.com`. Other Blockscout instances need their own registration with the added host.

- The survey figures for the free tier are 100,000 credits per day and 5 requests per second. Treat them as the survey's record, not as a live measurement.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
