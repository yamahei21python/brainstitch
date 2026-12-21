# Simular Box (personal key)

- `custom.simular-box-key` connects Muse to Simular Box through its hosted MCP server at `https://mcp.box.simular.ai/mcp`. It authenticates with a personal key the user created at `https://box.simular.ai/access`, sent as a bearer header.

- The account is the dedicated Google account `user@example.com`. Its one box is named `main` with id `cb-e8b7a18d76ad`, verified on 2026-11-10.

- Helpers live in `~/workspace/custom-connectors/custom.simular-box-key/bin/`. `client.py` lists the server tools and calls one tool per run, with the tool arguments read from a JSON file.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "simular-box-key",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["mcp.box.simular.ai"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.simular-box-key/bin/client.py call-tool --name box_list --arguments-file <path-to-json-with-empty-object>
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

- The user can revoke or rotate the key at `https://box.simular.ai/access` under Keys and devices. A revoked key fails with 401 until the user registers a fresh one.

## List the server tools

- List every tool the server offers, with input schemas. The server returned 37 tools in one page with no cursor on 2026-11-10.

```text
python3 ~/workspace/custom-connectors/custom.simular-box-key/bin/client.py list-tools
```

- The client only calls tools named in its `ALLOWED_TOOLS` set. Tools the server adds later stay blocked until Muse reviews their schema and adds them.

## Check the box and the account

- Read the account boxes with `box_list`. It takes no arguments and returns each box name, id, state, image and live view URL.

- Read one box with `box_status`. It takes an optional `box` name or id and returns the state, image, whether an upgrade is available and the last save time.

- Read metered model usage with `usage`. It takes no arguments and returns requests, tokens and cost for today and this month. Calls Muse makes with its own model are not metered here and showed zero after the verification calls.

- `billing` is verified to return the error text "box plans are not enabled" on this free account. Treat that answer as the free plan state, not as a connection failure.

## Run commands on the box

- Run a bash command with `shell`. Write the arguments as one JSON object with a required `command` string, an optional `box` name or id and an optional `timeout_s` up to 600.

```text
python3 ~/workspace/custom-connectors/custom.simular-box-key/bin/client.py call-tool --name shell --arguments-file <path-to-json>
```

- The shell session persists on the box and starts in `/workspace` as user `user`. Verified on 2026-11-10 with a read-only command that returned the kernel, 2 cores, 3.8 GiB of memory and a 20 GB root disk.

- Output over about 30 KB keeps only its head and tail. Save long output to a file on the box and read it back in parts.

## Use the box gateway models

- Scripts run with `script_run` can call Simular gateway models through the desk library at `/opt/desk/lib/desk.mts`. Its `ask` helper answers a prompt with optional screenshot images, `ground` returns the desk coordinates of a described element in a PNG, and `decide` and `look` return judgments about a desktop state.

- Verified on 2026-11-10 with one `ask` call that returned the requested word. The script result recorded the serving model as `anthropic/claude-sonnet-5` with 18 input tokens and 4 output tokens in the script level usage record.

- The account level `usage` meter still showed zero requests right after that call. Treat the gateway billing path as not yet fully observed, and check both the script level usage record and the account meter after real work.

## Other allowed tools

- The client also allows the file tools `read_file`, `write_file`, `edit_file` and `list_dir`, the browser tools `browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_read`, `browser_fetch`, `browser_fill` and `browser_tabs`, the desktop tools `screenshot`, `computer_state`, `computer_act`, `desk`, `gui_plan` and `script_run`, and the box tools `box_ensure`, `box_wake`, `box_hibernate`, `box_save`, `box_snapshots`, `box_view` and `box_approvals`. These are allowed but untested as of 2026-11-10.

- The client blocks `box_create`, `box_delete`, `box_restore_paths` and `box_upgrade`, and the token tools `box_view_token`, `box_approval_token` and `box_approval_answer`. Add one only after the user approves that class of action.

## Recover from errors

- A tool result with `isError` true is a tool failure, not a transport failure. Read its text before deciding the next step, and check the current state with a read before retrying a change.

- A box asleep for 14 days in a row is deleted with its files. Wake it with `box_ensure` before relying on its state after a long idle period.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The free account holds one box. The box itself is free, and Simular model calls draw on the account daily credits, shown as 1,000 credits on 2026-11-10.

- The box is a desktop for agent work, not a public server. It sleeps when idle and wakes in about a second when a client connects.

- The separate OAuth registration `custom.simular-box` exists but holds no credential. This key based connector is the working route.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
