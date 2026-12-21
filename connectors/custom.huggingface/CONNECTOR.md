# Hugging Face

- `custom.huggingface` connects Muse to Hugging Face through its REST API at `huggingface.co`. It authenticates with the registered `api_key` credential, which the provider reads from the `Authorization: Bearer` header.

- The account is the Muse dedicated account `kentasatomuse` (Kenta Sato), created and email-verified on 2026-10-31. The helper is `~/workspace/custom-connectors/custom.huggingface/bin/hf_api.py`. It verifies the stored token with a whoami read. The token itself never appears in the helper.

- The CLI wrapper is `~/workspace/custom-connectors/custom.huggingface/bin/hf_cli.py`. It passes the runtime surrogate as `HF_TOKEN` to the VM hf CLI 2.4.0 and stores nothing on disk.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "huggingface",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["huggingface.co"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.huggingface/bin/hf_api.py whoami
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Verify the stored token

- Run the whoami read against the token owner account:

```text
python3 ~/workspace/custom-connectors/custom.huggingface/bin/hf_api.py whoami
```

- The output is JSON with the HTTP status and, on a 200, the account name, full name, email, email verification flag and the token display name and role. A 200 response proves the stored token works.

## Run the hf CLI with the stored token

- Run any hf CLI command through the wrapper:

```text
python3 ~/workspace/custom-connectors/custom.huggingface/bin/hf_cli.py auth whoami
```

- The wrapper forwards every argument to `~/.local/bin/hf`. Plain `hf auth whoami` without the wrapper does not use the stored token and reports Not logged in, because no local login file is created by design.

## Recover from errors

- A 401 with the message Invalid username or password is also what Hugging Face returns to a request with no credential at all, so that message alone does not distinguish a missing credential from a rejected token value. Confirm the helper attached the Bearer surrogate and that the egress approval was granted before treating the stored value as wrong.

- When a stored value that was carried and approved still returns 401, the pasted value itself is the likely fault. Create a fresh Read token in Settings and re-enter it through a reconnect link. In the controlled browser the token dialog Copy button did not actually place the value on the clipboard on 2026-10-31, as the user reported. Selecting the displayed token text and copying it manually is what worked for the verified value.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Verification status on 2026-10-31: verified end to end with the second stored value. The whoami read returned 200 with name kent..., email verified, token display name muse-dedicated-2 and role read. The CLI wrapper printed Logged in with user kent..., and a models list read returned rows.
- UPDATED 2026-11-07: the stored credential was replaced (Vault reconnect, user-pasted) with the Write token muse-dedicated-write; whoami re-verified (200, name kentasatomuse, token muse-dedicated-write, role write). The dataset repo kentasatomuse/uzu-results was created with this connector the same day. The old read token muse-dedicated-2 still exists on the account but is no longer the stored credential.

- The first stored value, copied from the muse-dedicated token dialog, returned 401 on the whoami read even though the Bearer surrogate was attached and the request was approved, and the CLI wrapper returned Invalid user token on it. The working value is the muse-dedicated-2 token, which the user copied by selecting its text manually after the dialog Copy button failed to copy it. The earlier muse-dedicated token never verified and can be deleted in Settings when convenient.

- The stored token is the Write token named muse-dedicated-write on the dedicated account (since 2026-11-07). It can create repositories and upload files; Spaces publishing is unused.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
