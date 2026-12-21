# Zro

- `custom.zro` connects Muse to Zro (MoonMath) through its OpenAI-compatible REST API. It authenticates with the registered `api_key` credential as a Bearer header and calls only `zro.moonmath.ai`.

- The account is the dedicated account user@example.com on the Free plan. The free tier gives a daily usage pool for DeepSeek V4.1 Flash and GLM-5.3 Flash that resets every day, and prepaid top-up credit is separate.

- Helpers live in `~/workspace/custom-connectors/custom.zro/bin/`. `zro_api.py` lists models and runs a minimal chat completion, and `opencode_zro.py` runs opencode v2 with the Zro provider backed by this connection.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "zro",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["zro.moonmath.ai"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.zro/bin/zro_api.py models
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List models

- Read the model catalog for the connected key. Verified 2026-11-01 with HTTP 200 and six model ids, including `deepseek-v4.1-flash` and `glm-5.3-flash` plus their `zro/` prefixed forms and `deepseek-v4-flash-0731`.

```text
python3 ~/workspace/custom-connectors/custom.zro/bin/zro_api.py models
```

- The output carries the HTTP status, the elapsed seconds, the model count and the model ids.

## Run a chat completion

- Send one user message and read the reply text and token usage. Verified 2026-11-01 with HTTP 200 on `deepseek-v4.1-flash`. The first call took about 33 seconds, so allow a generous timeout.

```text
python3 ~/workspace/custom-connectors/custom.zro/bin/zro_api.py chat "Reply with exactly: OK" [model]
```

- The model argument is optional and defaults to `deepseek-v4.1-flash`.

## Check remaining free usage

- Read the account status, including the daily free pool, with the same Bearer key. Verified 2026-11-01 with HTTP 200. The response carries the key alias, `billing.free.remainingPercent`, `billing.free.resetsAt` (the reset is 00:00 UTC, which is 09:00 JST), and `activity30d` with exact request and token counts split into input, output and cache-read tokens, plus `spend`.

```text
python3 ~/workspace/custom-connectors/custom.zro/bin/zro_api.py status
```

- The remaining percent lags real consumption and updates in steps. On 2026-11-01 opencode-sized calls were already refused when the display still said 17 percent left, and small API calls still passed after that. Treat a successful small call, not the displayed percent, as the ground truth near the tail.

## Run opencode v2 on Zro

- Run opencode v2 with a temporary config whose Zro provider carries the surrogate key. The wrapper refuses to run in a directory that already holds an opencode config, and it removes its temporary config when the run ends. Verified 2026-11-01 with a `run` probe that returned the expected text in about 41 seconds.

```text
python3 ~/workspace/custom-connectors/custom.zro/bin/opencode_zro.py run --model zro/deepseek-v4.1-flash "..."
```

- The provider offers `deepseek-v4.1-flash` and `glm-5.3-flash`, each with a 1.0M context limit and a 64K output limit as listed by the `zro` CLI catalog.

## The zro npm launcher

- The vendor launcher `@moonmath-ai/zro` (CLI version 0.4.2) is installed globally on the VM, and `zro install opencode` and `zro install opencode2` have placed opencode 1.19.5 at `/usr/bin/opencode` and opencode2 2.2.5 under `~/.opencode/bin/`. The `~/.opencode/bin` directory is not on the default PATH, so prefix PATH when calling `zro opencode2`.

- The CLI login stored on the VM came from a key the user pasted in chat. Whether it is the same key as this connection's key is unconfirmed. Both routes ended at the same wall on 2026-11-01, described next.

## Recover from errors

- HTTP 402 with error code `key_quota_exceeded` means the API key has reached its own spend limit. On 2026-11-01 a handful of calls succeeded first (a models list, a tiny chat and one opencode run) and every call after that returned 402, so the key's limit is very small and cumulative use exhausts it. The account's daily free pool does not bypass the per-key limit. The fix is on the Zro dashboard API keys page, where the user raises or removes the key's spend limit, or creates a new key with a workable limit and hands it over again with a reconnect.

- A run that fails in a directory can leave a stale opencode server behind for that directory, and the next run there can fail with `Model unavailable` even though the model is fine. Run in a fresh directory instead of retrying in the same one.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- The daily free pool measured on 2026-11-01 is roughly one million total tokens per day. The tail is two-stage: from about 945,000 cumulative total tokens, requests carrying `stream: true` or a `tools` array (which means all opencode traffic) are refused with a free-usage error, while plain chat completions still pass regardless of prompt size (verified to 40,036 tokens) or max_tokens (verified to 65,536). Everything is refused once the cumulative total reaches about 1,017,000, when the status display also reaches 0 percent. About 78 percent of the consumed total was cache-read tokens, because every opencode step resends the context, so multi-step tasks drain the pool far faster than their fresh-token count suggests. A full burn-test report lives at `~/workspace/zro-burn-test/REPORT.md`.

- This connector reaches only the inference API on `zro.moonmath.ai`. Account management such as creating keys or changing a key's spend limit happens in the Zro dashboard and is untested through this connector.

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
