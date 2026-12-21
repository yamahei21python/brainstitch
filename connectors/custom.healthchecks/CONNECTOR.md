# Healthchecks

- `custom.healthchecks` connects Muse to the Healthchecks.io management API at `healthchecks.io`. It authenticates with the registered `api_key` credential, which the provider reads as the `X-Api-Key` header.

- The account is the dedicated account `user@example.com`, registered 2026-11-03 with the email magic-link sign-in. The credential is the project's read-write API key, created in Project Settings, API Access. The read-only key and the Ping key were left unset.

- Helpers live in `~/workspace/custom-connectors/custom.healthchecks/bin/`. `healthchecks_api.py` lists checks and channels and can issue an arbitrary GET against the v3 API.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "healthchecks",
  "auth_scheme": "api_key",
  "placement": "custom_header:X-Api-Key",
  "api_hosts": ["healthchecks.io"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.healthchecks/bin/healthchecks_api.py checks
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List checks and channels

- List every check in the account's projects, or every notification channel. Each command prints a JSON object with `status` and `body`. Verified 2026-11-03: `checks` returned 200 with the auto-created "My First Check" (status new, 0 pings).

```text
python3 ~/workspace/custom-connectors/custom.healthchecks/bin/healthchecks_api.py checks
python3 ~/workspace/custom-connectors/custom.healthchecks/bin/healthchecks_api.py channels
python3 ~/workspace/custom-connectors/custom.healthchecks/bin/healthchecks_api.py get /api/v3/<path> key=value ...
```

- Each check carries `uuid`, `ping_url` (on hc-ping.com), `update_url`, `pause_url`, `resume_url`, `timeout` and `grace` in seconds, and `status`.

## Ping a check

- A job reports success by requesting its check's `ping_url`. The ping endpoint is unauthenticated and keyed by the check UUID alone, so pinging does not use this connector's credential.

```text
curl -m 10 https://hc-ping.com/<check_uuid>
```

- This exact call is untested from this environment. The `/start`, `/fail` and `/log` suffixes on the ping URL are documented by the provider and are also untested here.

## Recover from errors

- A 401 means the API key was not accepted. Check the placement first, then reconnect only if a request that carried the credential was still rejected.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The free Hobbyist plan allows 20 checks and keeps 100 log entries per check, per the service survey record. Treat those figures as the survey's record, not as a live measurement.

- Write operations (creating, updating, pausing and deleting checks) are not wrapped by the helper yet. Use the v3 API paths from the provider documentation when a task needs them, and label them untested until run.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
