# PLaMo

- `custom.plamo` connects Muse to the PLaMo API (Preferred Networks) at `api.platform.preferredai.jp`. It authenticates with the registered `api_key` credential, which the provider reads from the `Authorization: Bearer` header.

- The account is the Muse dedicated account `user@example.com`, registered on 2026-10-31 on the **Free plan** (usage caps and rate limits; PLaMo Chat included). The Standard metered plan was not selected and no payment information was entered. The Free plan allows a single Personal API key with no name field; that key (issued 2026-10-31) is the stored credential.

- The helper is `~/workspace/custom-connectors/custom.plamo/bin/plamo_api.py` with `models`, `chat` and `respond` subcommands. The key itself never appears in the helper.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "plamo",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.platform.preferredai.jp"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.plamo/bin/plamo_api.py models
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Verified behaviour (2026-10-31)

- `GET /v1/models` returned 200 with 6 models: plamo-1.0-prime, plamo-2.0-prime, plamo-2.1-prime, plamo-2.2-prime, plamo-3.0-prime, plamo-3.1-prime.
- `POST /v1/chat/completions` with plamo-3.1-prime returned 200 in about 1.2 seconds for a short Japanese question (25 tokens total). This is the verified generation path.
- A terse English instruction-style prompt ("Reply with exactly: OK") was rejected once with HTTP 400 `content_filter` by the plamo-guardrail input check. Ordinary natural-language prompts pass. If a prompt is blocked, rephrase it before suspecting the key.
- The first `POST /v1/responses` check timed out at 60 seconds with no response body. Treat the Responses endpoint as unverified until a later check succeeds; prefer chat completions.
- Console facts from registration: Web search quota displayed as 今日 0 / 60 回, 今月 0 / 200 回 (campaign terms on the official page said this free search allowance runs to 2026-11-30). PLaMo Chat is at https://chat.plamo.preferredai.jp/ and signs in with the same account.

## Use from opencode

- The opencode v2 wrapper is `~/workspace/custom-connectors/custom.plamo/bin/opencode_plamo.py`. It writes a temporary `opencode.jsonc` in the current directory defining an OpenAI-compatible provider `plamo` (baseURL `https://api.platform.preferredai.jp/v1`, apiKey = the runtime surrogate, all 6 models), runs `opencode2`, and deletes the file afterwards. It refuses to run when a config already exists in the directory, and it gives the child process stdin from DEVNULL. Verified on 2026-10-31: `run --model plamo/plamo-3.1-prime` answered a Japanese question correctly in about 5 seconds.
- Model definitions must carry an output limit (`limit.output` 16384 in the wrapper). Without it, opencode sends a `max_completion_tokens` above PLaMo's cap and the API returns 400 "max_completion_tokens must be less than or equal to 20480".
