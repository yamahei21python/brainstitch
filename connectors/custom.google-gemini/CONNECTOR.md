# Google Gemini

- `custom.google-gemini` connects Muse to the Google Gemini API over HTTPS. It authenticates with the registered `api_key` credential and calls only `generativelanguage.googleapis.com`.

- Helpers live in `~/workspace/custom-connectors/custom.google-gemini/bin/`. The one helper is `gemini_api.py`, which lists models, creates a Live ephemeral token and synthesizes speech.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "google-gemini",
  "auth_scheme": "api_key",
  "placement": "custom_header:x-goog-api-key",
  "api_hosts": ["generativelanguage.googleapis.com"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.google-gemini/bin/gemini_api.py models
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## List models

- List the models visible on this account. Use it to prove the key works and to confirm exact model strings before building on one.

```text
python3 ~/workspace/custom-connectors/custom.google-gemini/bin/gemini_api.py models
```

- The command prints the total count and the names that mention Live, TTS or the 3.8 family. Verified 2026-10-29: 50 models on both v1beta and v1alpha, including `gemini-3.8-flash-tts` and `gemini-3.8-flash-lite-tts`. No Live or native-audio model appears in either list.

## Synthesize speech (TTS)

- Synthesize speech with the TTS model from the voice system config. The helper reads the text from stdin and writes raw 24 kHz mono PCM to the output file.

```text
python3 ~/workspace/custom-connectors/custom.google-gemini/bin/gemini_api.py tts --voice Kore --out out.pcm < text.txt
```

- The model comes from `~/workspace/voice-system/live_config.json` and was `gemini-3.8-flash-tts` when verified. Verified 2026-10-29: one batched request with 102 characters of Japanese in voice Kore returned 898,918 bytes of PCM, which the voice system split into its 10 aizuchi clips.

## Create a Live ephemeral token

- Create a Gemini Live ephemeral token with the model, instructions and tools locked from `~/workspace/voice-system/live_config.json`.

```text
python3 ~/workspace/custom-connectors/custom.google-gemini/bin/gemini_api.py live-token
```

- Verified 2026-10-29: this returns HTTP 200 with a token name on the current account. The REST path is `/v1beta/auth_tokens` and the constraints field is `bidiGenerateContentSetup`, with the response modalities nested under `generationConfig`. The model in the voice system config is `gemini-3.8-live`.

- A full constrained WebSocket session was verified from the VM the same day (probe at `~/workspace/tools/live-test/live_probe.py`): setup completed, a resumption handle was issued, a Japanese greeting was answered with direct audio (first audio ~1.1 s), a weather request produced a `delegate_job` tool call with the user's words as the instruction, and an injected result was spoken back (~9 s of audio). One quirk: Google's 101 upgrade response carries `Connection: close` instead of `Connection: Upgrade`, which strict WebSocket clients reject; browsers accept it, and the probe relaxes exactly that one check.

## Recover from errors

- HTTP 404 from a token request means the path is wrong. The token resource lives at `/v1beta/auth_tokens`. A path such as `/v1alpha/authTokens` returns 404 with an empty body for every request body, which looks like an account problem but is not one.

- HTTP 400 with an unknown-field message means a field name or nesting level is wrong. The error names the field. `liveConnectConstraints` is not a field of the REST resource, and `responseModalities` belongs under `generationConfig` inside `bidiGenerateContentSetup`.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- No Live model appears in this account's models list, even though Live token creation works. The models list is not a capability check for Live. Do not conclude Live is unavailable from the list alone.

- The credential reaches requests only through the connector surrogate exchange. It cannot be read back as a value, so programs outside Muse, such as the voice queue service, cannot use this connection. The service keeps returning 503 for its own token issuance until it gets a key of its own.

- Free tier quotas for the 3.8 models are not published. AI Studio shows the per-project values.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
