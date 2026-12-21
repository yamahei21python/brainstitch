# Tavily

- `custom.tavily` connects Muse to Tavily through its REST API and its hosted MCP server. It authenticates with the registered `api_key` credential and calls only `api.tavily.com` and `mcp.tavily.com`.

- Helpers live in `~/workspace/custom-connectors/custom.tavily/bin/`. `tavily_api.py` runs REST search and extract. `client.py` is the MCP client template configured for the hosted Tavily MCP server.

## Connect

- Connected and verified on 2026-10-31: the user created an API key named `muse-dedicated` on the Tavily dashboard and pasted it into the capture link. Verified the same night: REST search returned ranked results (response_time ~1.5s) and the MCP client's `list-tools` returned the hosted tool list (including tavily_research). To reconnect, issue a fresh capture link with these exact details:

```json
{
  "provider": "tavily",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.tavily.com", "mcp.tavily.com"]
}
```

- Account state verified 2026-10-31: the dedicated account user@example.com (佐藤健太) is registered via Google sign-in. Dashboard at https://app.tavily.com/home shows workspace Personal, plan Researcher, usage 0 / 1,000 credits. No API key was created in this run, no paid plan started, no payment method added.

- The user's one step, in order: (1) in the Tavily dashboard create an API key named `muse-dedicated`; (2) paste that key into the capture link the main agent issues. Only after that step can the helpers below run. Do not ask the user to paste a key in chat.

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.tavily/bin/tavily_api.py search --query "Tavily" --max-results 3
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Search the web

- Search returns ranked results with titles, URLs, scores and snippets. This is a read only operation.

```text
python3 ~/workspace/custom-connectors/custom.tavily/bin/tavily_api.py search --query "<query>" --max-results 5
```

- Inputs are the query and an optional result count. Output prints HTTP status, elapsed seconds and the JSON response. Basic search costs 1 credit per request and advanced search costs 2 credits per request, per the provider credit docs.

## Extract a page

- Extract returns structured content for one or more URLs. This is a read only operation.

```text
python3 ~/workspace/custom-connectors/custom.tavily/bin/tavily_api.py extract --url "<url>"
```

## Hosted MCP server

- The hosted MCP server lives at `https://mcp.tavily.com/mcp/` and accepts the API key as a Bearer header. `client.py` already sets that endpoint and provider. Its `ALLOWED_TOOLS` set is intentionally empty until a keyed `list-tools` run confirms the exact tool names, so add a tool name only after inspecting its schema.

```text
python3 ~/workspace/custom-connectors/custom.tavily/bin/client.py list-tools
python3 ~/workspace/custom-connectors/custom.tavily/bin/client.py call-tool --name <tool> --arguments-file <path-to-json>
```

- Candidate tool names from the provider MCP docs, unverified until `list-tools` runs: tavily-search, tavily-extract, tavily-map, tavily-crawl, tavily-research. Do not call one until `list-tools` confirms it.

- Never put the key in the MCP URL query string. The Bearer header route is the safe route for this connector.

## Recover from errors

- A 401 or 403 means the credential is missing, wrong or not yet registered. Check the connection first and do not retry with a different key from chat.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Free plan verified on the provider docs page (updated 2026-10-28) and on the dedicated account dashboard 2026-10-31: 1,000 API credits every month, no credit card required. Basic search 1 credit, advanced search 2 credits.

- Live search and extract through this connector are untested until the key step above completes. The keyless Tavily mode was not used, because the task requires the dedicated account.

## Routing memo

- Stage 1 text retrieval: Tavily search is the first choice once the key step completes. Stage 2 page text: Tavily extract, or the local stack. Stage 3 browser only: login, forms or JavaScript required pages. Current state: account registered, key pending, live verification pending.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
