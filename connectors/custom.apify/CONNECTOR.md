# Apify

- Use `custom.apify` to call the Apify REST API at `https://api.apify.com/v2` for the user's dedicated Apify account. It authenticates with the registered `api_key` credential as an Authorization Bearer header and calls only `api.apify.com`.

- Helpers live in `~/workspace/custom-connectors/custom.apify/bin/`. Use `apify_api.py` for the account check (`me`) and a light Actors list read (`actors`).

- The account is the dedicated account registered on 2026-11-01 with email user@example.com, username `cerebral_tulle_gee` and Apify user ID uaDejE6gHiXa3FV05 on the FREE plan. Expect that username from verification, not the `kentasatomuse` name used on other dedicated services.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "apify",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.apify.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.apify/bin/apify_api.py me
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Verify the account

- Read the account that the stored token belongs to. This read proves the credential works and shows which account it reaches:

```text
python3 ~/workspace/custom-connectors/custom.apify/bin/apify_api.py me
```

- Read `id`, `username`, `email` and `plan_id` from the output. Verified on 2026-11-01 with HTTP 200 in about 1 second, returning id uaDejE6gHiXa3FV05, username cerebral_tulle_gee, the dedicated email and plan FREE.

## List the account's Actors

- List the first page of Actors owned by the account. This is a light read and changes nothing:

```text
python3 ~/workspace/custom-connectors/custom.apify/bin/apify_api.py actors
```

- Read `total`, `count_returned` and `names` from the output. Verified on 2026-11-01 with HTTP 200 and total 0, because the new account has no Actors yet. Pagination uses `limit` and `offset` query parameters.

## Recover from errors

- A slow first call can time out while the credential approval is still pending, even though the API itself answers in about a second. Run the same read once more after the approval lands before treating the credential as broken.

- An unauthenticated request to `https://api.apify.com/v2/users/me` returns 401 in under a second, so a fast 401 means the credential was not attached or was rejected, not a network failure.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Only the two read operations above are verified. Running Actors, datasets, tasks, schedules and webhooks are untested through this connector.

- The stored token is the Default API token created on sign-up. It gives full API access to the account, so treat any write operation as the user's account acting.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
