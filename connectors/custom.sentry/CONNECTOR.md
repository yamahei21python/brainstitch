# Sentry

- `custom.sentry` connects Muse to the Sentry API at `sentry.io`. It authenticates with the registered `api_key` credential, which the provider reads as an `Authorization: Bearer` header.

- The account is the dedicated account `user@example.com`, registered 2026-11-03 with Google sign-in. The organization is "muse" (slug `muse-00`, US data location, free plan); no project existed as of registration. The credential is the personal auth token named "muse", created with read-only scopes only: `org:read`, `project:read`, `event:read`, `member:read`.

- Helpers live in `~/workspace/custom-connectors/custom.sentry/bin/`. `sentry_api.py` lists organizations and projects and can issue an arbitrary GET against the API.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "sentry",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["sentry.io"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.sentry/bin/sentry_api.py orgs
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match. A 403 on a specific resource usually means the token's read-only scopes do not cover it.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List organizations and projects

- List the organizations the token can see, or the projects inside one organization. Each command prints a JSON object with `status` and `body`. Verified 2026-11-03: `orgs` returned 200 with the single organization `muse-00` (name "muse", status active, region URL https://us.sentry.io).

```text
python3 ~/workspace/custom-connectors/custom.sentry/bin/sentry_api.py orgs
python3 ~/workspace/custom-connectors/custom.sentry/bin/sentry_api.py projects muse-00
python3 ~/workspace/custom-connectors/custom.sentry/bin/sentry_api.py get /api/0/<path> key=value ...
```

## Recover from errors

- A 401 means the token was not accepted. Check the placement first, then reconnect only if a request that carried the credential was still rejected.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The token is read-only by design. Creating projects, sending events, or changing settings is outside this connector's scopes; event ingestion uses a project's DSN, which is a separate credential not held here.

- Only the two list commands above are wrapped and verified. Issue and event reads go through the `get` passthrough and are untested until run (there were no projects or events at registration time).

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
