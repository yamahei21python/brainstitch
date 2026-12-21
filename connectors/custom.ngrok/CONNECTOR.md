# Ngrok

- `custom.ngrok` stores the ngrok agent authtoken for the dedicated account (user@example.com, Free plan, static dev domain womanless-evaluator-sleet.ngrok-free.dev) in Muse's registered connection. It was registered as an api_key connection with host `api.ngrok.com` and placement `bearer_header`, but read the verified limitation below before using it for the ngrok agent.

- Helpers live in `~/workspace/custom-connectors/custom.ngrok/bin/`. `ngrok_tunnel_test.py` runs a short-lived tunnel test with a dummy local server and stops everything afterwards.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "ngrok",
  "auth_scheme": "api_key",
  "placement": "bearer_header",
  "api_hosts": ["api.ngrok.com"]
}
```

- The user pasted the authtoken from the dashboard Your Authtoken page (https://dashboard.ngrok.com/get-started/your-authtoken) into the capture link on 2026-10-31. Do not rotate the authtoken. Rotation lives in the dashboard Danger zone and is unnecessary.

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate. Muse swaps in the real credential only on an approved HTTP request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument or a log. Never ask the user to paste one in chat.

## Verified limitation: the surrogate does not authenticate the agent

- Verified 2026-10-31 by `ngrok_tunnel_test.py` and a manual rerun. Passing the runtime surrogate as `NGROK_AUTHTOKEN` to ngrok agent 3.39.13 fails with ERR_NGROK_105, "The authtoken you specified does not look like a proper ngrok authtoken", returned by the ngrok edge.

- The agent authenticates inside its own TLS session to the ngrok edge, so the surrogate exchange cannot rewrite it. The surrogate itself reaches the edge and fails the format check.

- This result says nothing about the stored value. The pasted authtoken may be perfectly correct and still cannot be used this way.

- Do not write an authtoken into `~/.config/ngrok/ngrok.yml` from this connection. Muse never holds the real value, only the surrogate.

- If a VM tunnel is ever required, the working route is the user running `ngrok config add-authtoken` in a terminal he controls, or running the agent on his own machine. Treat VM-side ngrok as unset until then.

## Agent install on the VM

- Install or reinstall the agent from the official package pool after a VM replacement wipes system packages. Verify the SHA256 against the pool Packages file before installing:

```bash
curl -fsSL https://ngrok-agent.s3.amazonaws.com/dists/bookworm/main/binary-amd64/Packages
curl -fsSL https://ngrok-agent.s3.amazonaws.com/pool/main/n/ngrok/ngrok_3.39.13-0_amd64.deb -o ngrok.deb
sha256sum ngrok.deb
sudo dpkg -i ngrok.deb
ngrok --version
```

- Version 3.39.13 was installed and verified this way on 2026-10-31.

## Operations

- Run the tunnel test helper to re-check the limitation or to prove any future route. It starts a dummy server on 127.0.0.1:18080, starts the agent with the surrogate, polls the local tunnels API for about 30 seconds, then stops both processes:

```bash
python3 ~/workspace/custom-connectors/custom.ngrok/bin/ngrok_tunnel_test.py
```

## Limits

- The ngrok REST API at api.ngrok.com uses separate API keys created in the dashboard, not the agent authtoken. REST API use through this connection is untested because the stored credential is an authtoken.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
