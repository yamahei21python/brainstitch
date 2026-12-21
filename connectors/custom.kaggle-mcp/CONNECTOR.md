# Kaggle MCP

- `custom.kaggle-mcp` connects Muse to Kaggle's official hosted MCP server at `https://www.kaggle.com/mcp` over Streamable HTTP. It authenticates with the dedicated Kaggle account's API token (a KGAT token) held by the registered `api_key` credential and sent as a Bearer header.

- The token belongs to the dedicated account `kentasatomuse` (user_id 37652220, display name Kenta Sato), verified on 2026-11-01 through `get_user_profile`, which returned `can_edit: true` for that profile.

- The helper is `~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py`. It offers `list-tools` and `call-tool`, and it refuses any tool that is not in its `ALLOWED_TOOLS` set.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "kaggle-mcp",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["www.kaggle.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name get_notebook_session_status --arguments-file <args.json>
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## How calls are shaped

- Write each call's arguments as one JSON object in a workspace file. Every tool takes a single `request` object, so the file looks like `{"request": {...}}`.

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name <tool> --arguments-file <path-to-json>
```

- Read the result from the `content` text payload, which is itself JSON. A tool failure can arrive with `isError` false and an `error` field inside the payload, so check the payload text as well as the exit code.

- Run `list-tools` to see all 76 tools and their schemas. Only the operations documented below are in `ALLOWED_TOOLS`. Review a new tool's schema before adding it.

## Check who the token belongs to

- `get_user_profile` reads one profile. Pass `request.userName` to fetch it:

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name get_user_profile --arguments-file <args.json>
```

- The result carries `user_id`, `display_name` and `can_edit`. It errors with "You must provide a username or user id" when the request names nobody.

## Read a kernel session status

- `get_notebook_session_status` reads the latest session state for one kernel. Pass `request.userName` and `request.kernelSlug` (the slug without the owner prefix):

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name get_notebook_session_status --arguments-file <args.json>
```

- The result is a small object such as `{"status": "COMPLETE"}`. It returns no session id.

## Start a kernel session

- `create_notebook_session` starts a run of a kernel's latest version and changes data. Pass `request.slug` with the owner prefix:

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name create_notebook_session --arguments-file <args.json>
```

- The result carries `metadata.kernelSessionId`, an integer. Keep it, because cancel needs it and no status call returns it.

## Cancel a running kernel session

- `cancel_notebook_session` stops one running session and changes data. Pass `request.kernelSessionId` from `create_notebook_session`:

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name cancel_notebook_session --arguments-file <args.json>
```

- An accepted cancel returns an empty object. Confirm the outcome afterwards with `get_notebook_session_status`.

- Verified limit from 2026-11-01: the session id that `create_notebook_session` returns belongs to an interactive session, not to a batch run. In a bridge test, a real batch run was started with `kaggle kernels push`, `create_notebook_session` then returned a fresh id, and cancelling that id through both this MCP tool and the raw kagglesdk `cancel_kernel_session` RPC (response errorMessage null) left the batch run RUNNING until its natural end.

- The Kaggle CLI and the classic REST API have no cancel operation, and no API returns a batch run's session id. For batch runs the only stop route that is proven to work is the web UI's Stop Session button, which produced CANCEL_ACKNOWLEDGED for a serve run on 2026-11-01.

## Save a notebook without running it

- `save_notebook` creates or updates a kernel's code without starting a session. A new kernel needs `request.slug` with the owner prefix, `request.newTitle`, `request.text`, `request.language`, `request.kernelType` and `request.isPrivate`:

```text
python3 ~/workspace/custom-connectors/custom.kaggle-mcp/bin/client.py call-tool --name save_notebook --arguments-file <args.json>
```

- The result carries `ref`, `url`, `version_number` and `kernel_id`. A bare slug without the owner prefix fails with "Invalid slug", and a new kernel without a title fails with "New kernels must have a title specified".

## Allowed but untested

- `get_notebook_info`, `list_notebook_session_output` and `get_accelerator_quota` are in `ALLOWED_TOOLS` but have not been called yet. Treat their results as unverified until a first call is checked.

## Recover from errors

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

- The client follows no redirects and retries nothing, and a call that gets no response for 45 seconds fails. Look up the affected session status before repeating a write.

## Limits

- A session id exists only when `create_notebook_session` returns one. A run started by `kaggle kernels push` exposes no session id through this connector, and cancel proved ineffective on batch sessions even with an id, so do not promise a programmatic stop for batch runs.

- The server exposes 76 tools and this connector allows only the ones documented here.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
