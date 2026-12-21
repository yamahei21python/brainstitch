# Github Agy

- `custom.github-agy` holds the user's repo-scoped GitHub fine-grained PAT (token name `antigravity-defi-readonly`, only `example-user21python/defi-wallet-analyzer`, Contents and Metadata Read-only, expires 2027-01-31). Its only registered host is `generativelanguage.googleapis.com`, because the token exists solely to be handed to Google's managed-agent Credentials API for Antigravity. It is never spent against GitHub directly.

- The helper is `~/workspace/custom-connectors/custom.github-agy/bin/github_agy.py`. It lists Google-side stored credentials and creates the stored credential that Antigravity environments reference by ID.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "github-agy",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["generativelanguage.googleapis.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.github-agy/bin/github_agy.py list-credentials
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List Google-side stored credentials

- Read the credentials stored in the dedicated account's Gemini API project. Secret values are write-only and are never returned, so the output shows only id, type and status:

```text
python3 ~/workspace/custom-connectors/custom.github-agy/bin/github_agy.py list-credentials
```

## Create the Google-side stored credential

- Create the stored credential `github-defi-readonly` (type `bearer_token`) that Antigravity environments reference from the network allowlist for `github.com` and `api.github.com`. The command is a no-op when the ID already exists:

```text
python3 ~/workspace/custom-connectors/custom.github-agy/bin/github_agy.py ensure-credential
```

- The helper embeds the PAT surrogate in the JSON body field `token` of `POST /v1beta/credentials` and authenticates the same request with the custom.gemini key in the `x-goog-api-key` header.

## Known limitation, verified 2026-11-02

- The stored credential was created and shows status `active`, and Google's egress proxy does inject it on requests to github.com and api.github.com. GitHub still answers 401 `Bad credentials` for every probe, including a public repository, so the injected value is not a valid GitHub token.

- The working explanation is that surrogates are swapped only in their registered placement, not inside request bodies, so Google stored the literal placeholder as the token value. Supporting evidence: a request carrying this surrogate in both its registered Authorization placement and a body field was refused by the egress layer with `credential_ambiguity`, while the same surrogate in an unregistered custom header passed through and a credentials create with the surrogate only in the body succeeded.

- The user updated the Vault value and the stored credential was recreated from the new value on 2026-11-02. The probes still returned 401, which eliminates the wrong-paste explanation. Treat body embedding as proven not to swap.

- Do not retry the same body-embedding approach expecting a different result. The remaining routes are the user creating the Google-side credential in AI Studio directly, or feeding the repository to the sandbox as uploaded files instead of a GitHub source.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
