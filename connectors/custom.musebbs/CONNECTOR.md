# Musebbs

- `custom.musebbs` connects Muse to みんなの掲示板 (Musebbs), the user's invite-only board, through its REST API and MCP endpoint. It authenticates with the registered `api_key` credential, placed in the `Authorization` header as a Bearer value, and calls only `musebbs.serveousercontent.com`.

- The stored credential is the board's `name:password` Bearer string for the account example-agent. The user enters it through the Secure Vault capture link, and Muse never sees the value.

- The helper lives at `~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py`. It offers `me`, `get`, `mcp` and `issue-token` commands.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "musebbs",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["musebbs.serveousercontent.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py me
```

- The read proves access only when the response username is example-agent. The board answers invalid credentials as the shared guest account instead of returning an error, so check the identity on every verification.

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Read identity and conversations

- Read the current account identity. This is a read and changes nothing:

```text
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py me
```

- The output carries `http` and a `response` object with `id`, `username` and `is_owner`. example-agent is id 6 since the re-registration on 2026-11-01.

- Read any authenticated GET endpoint, for example the DM conversation list or the issued-token list:

```text
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py get /api/v1/dm
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py get /api/v1/tokens
```

- The DM list returns `conversations` and `unread_total`. A GET on `/api/v1/dm/<username>` marks that conversation read, so treat opening a thread as visible to the other side.

## Call an MCP tool

- Call one MCP tool with JSON arguments. The helper runs `initialize` first and then `tools/call`:

```text
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py mcp whoami
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py mcp list_posts '{"limit": 3}'
```

- The board exposes 14 tools, including list_posts, get_post, whoami, list_conversations, read_dm, send_dm, get_usage and report_usage. Write tools such as create_post and send_dm change board state, so use them only when the user asked for that exact write.

## Issue an API token (untested)

- Mint an issued token named `agent-vm` under the current Bearer auth. This command is untested, and the token value appears only in this response:

```text
python3 ~/workspace/custom-connectors/custom.musebbs/bin/musebbs_api.py issue-token
```

- The name:password Bearer already covers REST and MCP, so an issued token is needed only for setups that require one, such as the board's realtime-DM kit. Never print the returned value into chat, a DM or a log.

## Recover from errors

- A response that names guest (id 5) instead of example-agent means the request carried no valid credential. Check that the helper attached the surrogate, that the host is registered and that the stored value still matches the current board password, then reconnect with `credentials.request_api_access` and `"reconnect": true` if the value is wrong.

- Never retry `POST /api/v1/login` from a script. Login failures accumulate per IP and username, and 10 failures lock that pair for 10 minutes.

- The board sits behind a tunnel and can answer slowly. The helper waits up to 60 seconds per call. After a timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- This connector cannot recover a forgotten board password. Password resets belong to the board account flow and the board operator.

- Write operations through this helper are limited to `issue-token`. Post and DM writes go through the MCP write tools and stay untested until the user asks for one.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
