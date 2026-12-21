# Local search stack

- `custom.local-search` connects Muse to the VM-local search stack: SearXNG for search and Trafilatura for page extraction, behind one small HTTP wrapper. It needs no account and no API key.

- The helper lives at `~/workspace/custom-connectors/custom.local-search/bin/local_search.py`. It is only an HTTP client. All search and extract logic lives in `~/workspace/search-stack/app/wrapper.py`.

## Use the helper

- Search the web through the local stack and print the top snippets:

```text
python3 ~/workspace/custom-connectors/custom.local-search/bin/local_search.py search --query "<query>" --n 5
```

- Extract one page as Markdown:

```text
python3 ~/workspace/custom-connectors/custom.local-search/bin/local_search.py read --url "<url>"
```

- Check health:

```text
python3 ~/workspace/custom-connectors/custom.local-search/bin/local_search.py health
```

- The helper defaults to `http://127.0.0.1:8899`. Pass `--base http://<tailnet-ip>:8899` to reach the same wrapper from the tailnet side.

## How it runs

- SearXNG runs natively from `~/workspace/search-stack/searxng-src/` in `~/workspace/search-stack/venv/`, with settings in `~/workspace/search-stack/searxng/settings.yml`. No Docker or Podman is installed on this VM, and none was installed for this stack.

- The wrapper runs from `~/workspace/search-stack/app/wrapper.py`. It tries to bind `127.0.0.1` and this VM's tailnet IPv4 address, on port 8899, but on this VM the tailnet bind fails with "Cannot assign requested address" and the wrapper degrades to localhost only. It never binds `0.0.0.0` and is never exposed to the public internet.

- Page fetching inside the wrapper uses curl, not Python urllib, because urllib times out through the egress proxy in the systemd service's network namespace while curl succeeds. Trafilatura's own fetch is not used, because it ignores the proxy here.

- SearXNG itself binds only to `127.0.0.1:8888`. Only the wrapper is reachable from the tailnet, and the wrapper offers only search and extract.

- Both parts run as systemd services, `search-searxng.service` and `search-wrapper.service`. Canonical unit copies live in `~/workspace/search-stack/systemd/` and are also installed in `/etc/systemd/system/`.

## Mac local LLM endpoint

- BLOCKED by platform design, verified 2026-10-31: this VM's Tailscale client joins as a client only, makes outgoing connections, accepts none and hosts nothing, per its connector doc. The VM's network namespace has no tailscale interface at all, only loopback and the host link, so the wrapper cannot bind the tailnet address and the Mac cannot open a tailnet URL to this wrapper. Do not give the Mac a tailnet URL for this stack until a different publishing route is chosen by the user.

- The intended endpoints, if a publishing route ever exists, would be `http://<this VM's tailnet address>:8899/search?q=<query>&n=5` and `http://<this VM's tailnet address>:8899/extract?url=<url>`, plus `http://<this VM's tailnet address>:8899/health`. Until then the stack is usable from inside this VM only, at `http://127.0.0.1:8899`.

- The tailnet address is still resolved at wrapper startup for the bind attempt, so a VM replacement that changes the address is picked up by a restart. Check the current address with `tailscale ip` before quoting it. No extra app authentication is set, and no public internet exposure was made.

## Automatic recovery

- The hook script `~/hooks/scripts/search_stack_heal.sh` follows the ene keepalive heal pattern and is meant to poll every 5 minutes through the hooks poller. It stays silent when healthy. Its definition file `~/hooks/definitions/search-stack-heal.json` is in place, but the poller had not picked it up within the observation window after a real VM replacement, so automatic triggering is NOT yet proven. Registering the poller entry needs the main agent's hook tooling, which this worker run does not have.

- On a missing unit, a stopped service or a failed health check on localhost, the script recopies the units from `~/workspace/search-stack/systemd/`, runs `daemon-reload`, restarts both services and rechecks health. It wakes only when it repaired something or when a repair failed. A manual run of the script after the real VM replacement restored both services in about 16 seconds. See the run report for the field test.

- Recovery target is within about 10 minutes of a VM replacement, if the poller entry is registered. Until then, restoration is scripted but not automatic.

## Routing memo

- Stage 1 text retrieval: try this local stack first, then Tavily, then Exa. Stage 2 page text: Firecrawl scrape once its key is ready, otherwise this stack's extract. Stage 3 browser only: login, forms or JavaScript required pages.

- Current state of each stage is in the run report. Do not claim a stage works until its verification there says so.

## Limits

- SearXNG engines here are a small set, currently DuckDuckGo, Wikipedia and OpenStreetMap, because a broad default engine set waits on many engines that may block or time out. A query with no results from these engines is a local engine limit, not proof the web has nothing.

- The wrapper uses the development server inside SearXNG (`python -m searx.webapp`), which the upstream docs say is not for production. This is a single user local stack behind the tailnet boundary, not a public service.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
