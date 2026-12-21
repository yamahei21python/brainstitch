# Gemini

- `custom.gemini` connects Muse to the Gemini API through its REST API at `generativelanguage.googleapis.com`. It authenticates with the registered `api_key` credential, which the provider reads from the `x-goog-api-key` header.

- The helper is `~/workspace/custom-connectors/custom.gemini/bin/gemini_api.py`. It lists models and runs one text generation call. The API key itself never appears in the helper.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "gemini",
  "auth_scheme": "api_key",
  "placement": "custom_header:x-goog-api-key",
  "api_hosts": ["generativelanguage.googleapis.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.gemini/bin/gemini_api.py models
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List models

- Read the models the stored key can reach. Run this before any generation call in a new conversation:

```text
python3 ~/workspace/custom-connectors/custom.gemini/bin/gemini_api.py models
```

- The output is JSON with the HTTP status, the model count and the model names. A 200 response proves the stored key works.

## Generate text

- Run one text generation call with a model id taken from the models output:

```text
python3 ~/workspace/custom-connectors/custom.gemini/bin/gemini_api.py generate --model <model-id> --prompt "<prompt>"
```

- The output is JSON with the HTTP status, the returned text and the usage metadata. This operation spends free tier quota, so keep verification prompts trivial.

## Recover from errors

- A 400 response with reason `API_KEY_INVALID` means Google rejected the stored key value itself. Re-enter the full key through a reconnect link, copying it from the key detail view in AI Studio rather than the masked list display.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Verification status on 2026-10-31: verified end to end. The models call returned 200 with 50 models, and a generation call with `gemini-3.5-flash-lite` returned 200 with the expected text. The working stored key is the AI Studio key named `muse-dedicated-2`, copied from its creation dialog. The earlier key `muse-dedicated` never verified and can be deleted in AI Studio.

- Model availability note: `gemini-2.5-flash-lite` returned 404 as no longer available to new users, and its error message points to `gemini-3.5-flash-lite`. Prefer the current flash lite model for cheap verification calls.

- The Gemini CLI wrapper is `~/workspace/custom-connectors/custom.gemini/bin/gemini_cli.py`.. It fetches the surrogate at runtime and passes it as `GEMINI_API_KEY`, and it sets `GEMINI_CLI_TRUST_WORKSPACE=true` for headless runs. It stores nothing on disk. Verified on 2026-10-31: a headless run with `-m gemini-3.5-flash-lite` returned the expected text in about 5 seconds. The CLI default model returned 503 with long retries, so pass `-m gemini-3.5-flash-lite` for quick checks.

- The opencode v2 wrapper is `~/workspace/custom-connectors/custom.gemini/bin/opencode_gemini.py`. It writes a temporary `opencode.jsonc` in the current directory whose google provider apiKey is the runtime surrogate, runs `opencode2`, and deletes the file afterwards. It refuses to run when a config already exists in the directory. Verified on 2026-10-31: `run --model google/gemini-3.5-flash-lite` returned the expected text in about 2 seconds. Two traps are documented in the wrapper: the `{env:...}` apiKey form did not attach a key (Google answered unregistered callers), and the child process needs stdin from DEVNULL or `opencode2 run` waits for piped input and hangs.

- The Antigravity managed-agent wrapper is `~/workspace/custom-connectors/custom.gemini/bin/antigravity.py`. It POSTs to `/v1beta/interactions` with agent `antigravity-preview-09-2026` (default model Gemini 3.8 Flash) through the same `gemini_api.call` surrogate path. `run --prompt "..." [--system "..."]` starts a fresh remote sandbox; `continue --prompt "..."` resumes the saved interaction/environment (state in `~/workspace/antigravity-probe/last_state.json`, full responses archived in `~/workspace/antigravity-probe/runs/`); `fetch` downloads the current environment's whole workspace as a tar via `GET /v1beta/files/environment-{id}:download?alt=media` (the API key is not forwarded across Google's redirect) and extracts it under `~/workspace/antigravity-probe/snapshots/` — this is how agent-built projects are handed off to local work. The agent cannot touch any local system; the sandbox is Google-hosted and disposable. Output is a JSON summary whose `final` field holds the agent's final answer (taken from the `model_output` step; REST responses have no top-level `output_text`). Calls count against the project's separate Antigravity lane (60 RPM / 100K TPM / 100 RPD), not the 3.8 Flash direct lane. Verified 2026-11-01: fresh run, system-instruction marker, and context-carrying continuation all passed. IMPORTANT implementation facts learned the same night: (1) run/continue MUST stream (`stream: true`, SSE) — a non-streaming call was cut at ~270s ("Remote end closed connection") on a 337s task; the wrapper therefore always streams, archives the raw events, and then GETs the canonical interaction object. (2) The fetch snapshot is the WHOLE sandbox filesystem (~14.6MB incl. /usr), with the project under `./workspace`; extraction goes through GNU tar because sandbox tars contain device/fifo members Python's tarfile data filter rejects. A full greenfield flow (build unitconv v0 with tests in-sandbox → fetch → independent local pytest 20/20 pass) was verified end-to-end.

- The key belongs to the Muse dedicated Google account and its AI Studio default project. It stays on the free tier, and this connector does not manage billing or projects.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
