# Firecrawl

- `custom.firecrawl` connects Muse to Firecrawl through its REST API and its hosted MCP server. It authenticates with the registered `api_key` credential and calls only `api.firecrawl.dev` and `mcp.firecrawl.dev`.

- Helpers live in `~/workspace/custom-connectors/custom.firecrawl/bin/`. `firecrawl_api.py` runs REST scrape. `client.py` is the MCP client template configured for the hosted Firecrawl MCP server.

## Connect

- The connection is NOT yet registered. This worker run has no `credentials.request_api_access` tool, so the main agent must issue the capture link with these exact details. Reuse them to reconnect:

```json
{
  "provider": "firecrawl",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.firecrawl.dev", "mcp.firecrawl.dev"]
}
```

- Account state verified 2026-10-31: the dedicated account user@example.com (佐藤健太) is signed in via Google sign-in. Dashboard at https://www.firecrawl.dev/app/t/ig5r4YteubL shows 1,000 credits left, resets Nov 30, 0 used in the last 7 days. Whether the account was newly created or pre-existing could not be confirmed from the screen alone. No API key was manually created in this run, no paid plan started, no payment method added.

- The user's one step, in order: (1) in the Firecrawl dashboard create an API key; (2) paste that key into the capture link the main agent issues. Only after that step can the helpers below run. Do not ask the user to paste a key in chat.

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.firecrawl/bin/firecrawl_api.py scrape --url "https://example.com"
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Scrape a page to Markdown

- Scrape returns a page as clean Markdown. This is a read only operation.

```text
python3 ~/workspace/custom-connectors/custom.firecrawl/bin/firecrawl_api.py scrape --url "<url>"
```

- Inputs are the URL. Output prints HTTP status, elapsed seconds and the JSON response. One basic scrape costs 1 credit per page.

## Hosted MCP server

- The hosted MCP server lives at `https://mcp.firecrawl.dev/v2/mcp` and accepts the API key as a Bearer header. `client.py` already sets that endpoint and provider. Its `ALLOWED_TOOLS` set is intentionally empty until a keyed `list-tools` run confirms the exact tool names, so add a tool name only after inspecting its schema.

```text
python3 ~/workspace/custom-connectors/custom.firecrawl/bin/client.py list-tools
python3 ~/workspace/custom-connectors/custom.firecrawl/bin/client.py call-tool --name <tool> --arguments-file <path-to-json>
```

- Candidate tool names from the provider MCP docs, unverified until `list-tools` runs: firecrawl_scrape, firecrawl_search, firecrawl_parse. The hosted keyless tier exposes scrape, search and parse at a rate limit, but this connector uses the dedicated account key route. Do not call a tool until `list-tools` confirms it.

## Recover from errors

- A 401 or 403 means the credential is missing, wrong or not yet registered. Check the connection first and do not retry with a different key from chat.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Free plan verified on the provider pricing page (effective 2026-09-04): 1,000 credits every month, refreshed monthly, no credit card required. Scrape, crawl and map cost 1 credit per page or call, search costs 2 credits per 10 results, interact costs 2 credits per browser minute, JSON or question or highlight formats add 4 credits per page. Older secondary sources quoted 500 one-time credits; the current official page supersedes them.

- Live scrape through this connector is untested until the key step above completes.

## Routing memo

- Stage 1 text retrieval: Firecrawl search is not the first choice. Stage 2 page text: Firecrawl scrape is the first choice for a specified URL once the key step completes, ahead of the local stack when a page needs rendering. Stage 3 browser only: login, forms or JavaScript required pages. Current state: key pending, live verification pending.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
