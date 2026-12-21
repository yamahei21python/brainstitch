# Z.ai

- `custom.zai` connects Muse to the Z.ai general model API over REST. It authenticates with the registered `api_key` credential and calls only `api.z.ai`.

- The helper lives at `~/workspace/custom-connectors/custom.zai/bin/zai_api.py`. It sends chat completion requests and prints the HTTP status, elapsed seconds and the JSON response.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "zai",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.z.ai"]
}
```

- This registration is for a Standard API key. Standard keys and Coding Plan keys have been managed separately since 2026-10-16 and are not interchangeable.

- The key format on the provider side is an API Key ID and a secret joined by a dot. The full value is shown only once at creation, so a lost key means creating a new one.

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.zai/bin/zai_api.py chat --model glm-4.5-flash --prompt "Reply with exactly: CONNECTED" --max-tokens 200
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

## Use the helper

- Send one chat completion and print the full JSON response:

```text
python3 ~/workspace/custom-connectors/custom.zai/bin/zai_api.py chat --model <model> --prompt "<text>" --max-tokens <n> [--disable-thinking] [--timeout <seconds>]
```

- Check all three free Flash models in sequence with a minimal prompt:

```text
python3 ~/workspace/custom-connectors/custom.zai/bin/zai_api.py models-check
```

## API facts verified on 2026-10-26

- The general endpoint is `https://api.z.ai/api/paas/v4/chat/completions`. It takes a Bearer key and follows the OpenAI chat completions shape.

- The permanently free models are `glm-4.7-flash`, `glm-4.5-flash` and `glm-4.6v-flash`. Their input, cached input and output are listed as Free in the provider pricing page.

- The Coding Plan endpoints under `/api/coding/paas/v4` and `/api/anthropic` are a separate system. Do not route free Flash traffic there.

- Rate limits are concurrency based and are not published as RPM or daily numbers. The account specific values appear only in the logged in console under the rate limits page.

- Error 1302 means rate limited, 1305 means platform overload, 1313 means fair use throttling and 1113 means insufficient balance on a paid model.

## Verified results on 2026-10-26

- The stored credential was verified end to end through this helper. `glm-4.5-flash` returned HTTP 200 in 8.71 seconds, `glm-4.7-flash` with thinking disabled returned HTTP 200 in 1.92 seconds and `glm-4.6v-flash` returned HTTP 200 in 7.05 seconds.

- Latency on `glm-4.7-flash` varies sharply with platform congestion. An earlier direct test the same evening saw an HTTP 429 with code 1305 and a 46.6 second successful retry, so treat single timings as samples and not as guarantees.

- Function calling was verified on `glm-4.5-flash` in an earlier direct test. The model returned a correct `tool_calls` payload for a weather function in about 8.7 seconds.

## Untested

- Streaming responses, image input on `glm-4.6v-flash` and every paid model are untested through this connector.

- Wiring this key into OpenCode on the user Mac is untested. OpenCode has a built in `zai` provider for the general API and a separate `zai-coding-plan` provider, and only the general one matches this key.
