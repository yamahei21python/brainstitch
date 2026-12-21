# TickTick

- `custom.ticktick` connects Muse to TickTick through its official hosted MCP server at `https://mcp.ticktick.com`. It authenticates with the registered `api_key` credential (TickTick API Token) and calls only `mcp.ticktick.com` and `api.ticktick.com`.

- The helper is `~/workspace/custom-connectors/custom.ticktick/bin/client.py`, an MCP client with `list-tools` and `call-tool` commands. Only the tools in its `ALLOWED_TOOLS` set can be called.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "ticktick",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["mcp.ticktick.com", "api.ticktick.com"]
}
```

- The user creates the token in the TickTick web app under Settings, then Account & Security, then API Token.

- Before the first change in a conversation, prove access with a harmless read:

```text
echo '{}' > /tmp/tt-args.json
python3 ~/workspace/custom-connectors/custom.ticktick/bin/client.py call-tool --name list_projects --arguments-file /tmp/tt-args.json
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List projects

- Read the user's lists. Verified 2026-12-17, returned the welcome, personal, work and Inbox lists.

```text
python3 ~/workspace/custom-connectors/custom.ticktick/bin/client.py call-tool --name list_projects --arguments-file /tmp/tt-args.json
```

- Arguments are an empty JSON object. Each result item carries `id` and `name`. The Inbox list id reads `inbox` in this listing.

## Create a task

- Create one task. Verified 2026-12-17 with a test task in the Inbox.

```text
python3 ~/workspace/custom-connectors/custom.ticktick/bin/client.py call-tool --name create_task --arguments-file /tmp/tt-create.json
```

- The arguments file holds `{"task": {"title": "...", "projectId": "inbox"}, "client_timezone": "Asia/Tokyo"}`. The result carries the new task `id` and its real `projectId`, which for the Inbox looks like `inbox` followed by digits. Keep both for later updates.

## Other allowed tools

- `get_project_with_undone_tasks`, `search_task`, `list_undone_tasks_by_date`, `get_task_by_id`, `filter_tasks`, `list_completed_tasks_by_date` and `list_tags` read data. They are untested.

- `update_task`, `complete_task`, `delete_task`, `move_task` and `batch_add_tasks` change data. They are untested. `complete_task` and `delete_task` take `project_id` and `task_id`.

- Run `get_tool_details` with a `tool_name` argument to read the exact input schema before an unfamiliar call.

## Recover from errors

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The server offers 63 tools. Only the allowed subset in the client can run. Habits, focus, comments, columns, calendar and project management tools stay blocked until reviewed and added.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
