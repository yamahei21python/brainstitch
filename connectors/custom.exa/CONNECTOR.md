# Exa

- `custom.exa` connects Muse to Exa through its REST API and its hosted MCP server. It authenticates with the registered `api_key` credential and calls only `api.exa.ai` and `mcp.exa.ai`.

- Helpers live in `~/workspace/custom-connectors/custom.exa/bin/`. `exa_api.py` runs REST search. `client.py` is the MCP client template configured for the hosted Exa MCP server.

## Connect

- The connection is NOT yet registered. This worker run has no `credentials.request_api_access` tool, so the main agent must issue the capture link with these exact details. Reuse them to reconnect:

```json
{
  "provider": "exa",
  "auth_scheme": "api_key",
  "placement": "custom_header:x-api-key",
  "api_hosts": ["api.exa.ai", "mcp.exa.ai"]
}
```

- Account state verified 2026-10-31: the dedicated account user@example.com (佐藤健太) is registered via Google sign-in as a new account, team "佐藤健太's Personal". Dashboard at https://dashboard.exa.ai/home shows Remaining Balance $20.00, plan Free tier with $10 credits per month, no payment method added, no invoices. The onboarding screen showed "$10 in free credits — Already added to your Exa account". No API key was manually created in this run, but Exa auto-generated one key at onboarding completion; it was not copied or used, and whether to delete it is the user's separate decision. No paid plan started.

- The user's one step, in order: (1) in the Exa dashboard create an API key; (2) paste that key into the capture link the main agent issues. Only after that step can the helpers below run. Do not ask the user to paste a key in chat.

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.exa/bin/exa_api.py search --query "Exa" --num-results 3
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Search the web

- Search returns neural ranked results with titles, URLs and snippets. This is a read only operation.

```text
python3 ~/workspace/custom-connectors/custom.exa/bin/exa_api.py search --query "<query>" --num-results 5
```

- Inputs are the query and an optional result count. Output prints HTTP status, elapsed seconds and the JSON response.

## Hosted MCP server

- The hosted MCP server lives at `https://mcp.exa.ai/mcp` and accepts the API key in the `x-api-key` header. `client.py` already sets that endpoint and provider. Its `ALLOWED_TOOLS` set is intentionally empty until a keyed `list-tools` run confirms the exact tool names, so add a tool name only after inspecting its schema.

```text
python3 ~/workspace/custom-connectors/custom.exa/bin/client.py list-tools
python3 ~/workspace/custom-connectors/custom.exa/bin/client.py call-tool --name <tool> --arguments-file <path-to-json>
```

- Candidate tool names from the provider MCP docs, unverified until `list-tools` runs: web_search_exa, web_fetch_exa. The hosted server also works keyless at a free rate limit, but this connector uses the dedicated account key route. Do not call a tool until `list-tools` confirms it.

## Recover from errors

- A 401 or 403 means the credential is missing, wrong or not yet registered. Check the connection first and do not retry with a different key from chat.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Free allowance on Exa official pages in October 2026: $20 in credits at sign-up plus $10 every month, with search starting at $4 per 1,000 requests on the lite type and page contents at $1 per 1,000 pages. Older secondary sources quoted $10 onboarding plus $7 per month with a payment method on file; those figures disagree with the current official pages and must not be used for budgeting. The dashboard figure for the dedicated account is the final check and was not yet confirmed in this run.

- Live search through this connector is untested until the key step above completes. A later read-only dashboard check in a fresh session was blocked at sign-in (no saved login for exa.ai in that session), so re-access from a new session needs a saved sign-in or the user's sign-in approval; that block does not undo the registration above.

## Routing memo

- Stage 1 text retrieval: Exa search is a second choice after Tavily once the key step completes. Stage 2 page text: Exa contents or the local stack. Stage 3 browser only: login, forms or JavaScript required pages. Current state: key pending, live verification pending.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
