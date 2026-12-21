# Pi opencode Delegation（ラズパイ無料opencode委託）

Delegate work to **opencode on the user's Raspberry Pi 4** (Pi-example-user21),
using the free model `opencode/deepseek-v4.1-flash-free`. No provider
login, no cost. Use for implementation drafts, research notes, and
shell work that should run on the Pi itself (Xperia/povo environment,
always-on node). Mac-side delegation is a different skill:
`opencode_delegation`.

Verified by experiment 2026-12-20 (see 実測 below).

## Connection

- Pi: Tailscale `100.108.36.15`, user `example-user21`, passwordless sudo.
- SSH from the VM must go through the connect proxy:

```sh
ssh -o ConnectTimeout=20 \
  -o ProxyCommand="/home/<user>/workspace/bin/ssh-connect-proxy.py %h %p" \
  -i ~/.ssh/id_ed25519 example-user21@100.108.36.15 '<command>'
```

- opencode binary: `~/.opencode/bin/opencode` (v2.6.5). **Not on PATH**
  in non-interactive SSH — always use the full path.
- Free models (no login): `opencode models` lists 10, including
  `deepseek-v4.1-flash-free` (default choice), `big-pickle`,
  `mimo-v2.6-flash-free`, `nemotron-3.5-*-free`. A listed model can
  still be unavailable — trust a real run, not the list.

## The one rule: never run opencode in the foreground over SSH

Foreground `opencode run` over this SSH route dies with
`client_loop: send disconnect: Broken pipe` after ~30s and the output
is lost (experiment 2026-12-20: file never created). Always launch
detached with a log, then poll:

```sh
# launch (returns immediately)
ssh ... 'mkdir -p /tmp/oc-<task> && cd /tmp/oc-<task> && nohup bash -c "
  date +%s > start.txt
  timeout 600 ~/.opencode/bin/opencode run \
    -m opencode/deepseek-v4.1-flash-free \"<task text>\" > run.log 2>&1
  echo exit:\$? >> run.log
  date +%s > end.txt" > /dev/null 2>&1 & echo launched'

# poll (end.txt exists = finished; run.log tail = progress)
ssh ... 'cd /tmp/oc-<task> && ls; tail -20 run.log'
```

- One task = one fresh directory. Stale sessions in a reused directory
  are a known hang cause in opencode generally.
- `timeout` inside the Pi-side command is mandatory (free models can
  stall silently). 300–600s for normal tasks.
- SSH itself can take ~30s to connect when the Pi is on povo 128kbps
  tethering. Batch checks into one SSH call; do not poll in a tight
  loop. Poll every 45–60s at most.

## Task allocation (thin line: povo 128kbps ≈ 16KB/s)

Decided with the user 2026-12-20. Model inference is cloud-side, but
WebFetch, downloads, and every step's history resend travel over the
Pi's line (20KB context ≈1–2s, 100KB ≈7s, 1MB ≈70s per send).

**Assign to Pi opencode:**
- Code implementation/refactoring in files already on the Pi
  (small-to-medium scope, self-contained brief)
- Running tests/scripts on the Pi, local log/file summarization
- Drafting docs/configs from knowledge or material given in the brief
- Pi/Xperia-local chores (systemd units, config drafts, shell glue)

**Do NOT assign (keep on Muse / Mac opencode):**
- Web research / scraping (WebFetch runs on the Pi's line; slow and
  failure-prone — one page took 140s in a 2026-12-20 test)
- apt/npm installs, large clones, media or big-file handling
- Large-repo investigation (history resend multiplies the delay)
- Anything needing a big brief or many attached files

Rule of thumb: if the task's input+output is text-sized and the work
product lives on the Pi, delegate; if it needs the internet or bulk
data, don't. When the Pi is on fast Wi-Fi instead of povo, the web
restriction relaxes — check the current route before deciding.

## Writing the task text

- Self-contained: opencode cannot see this conversation. State the
  working directory, exact deliverable file(s), acceptance check
  ("run it and report output"), and limits ("do not touch other
  files", "no installs", "no network calls" as needed).
- Pi network may be povo 128kbps: avoid tasks needing large downloads
  or heavy WebFetch; text in/out is fine.
- For consequential work require identifiers in the report (file
  paths, command output verbatim).

## Verify independently

- "Done" in run.log is a claim. Re-run the deliverable yourself over
  SSH (test script, `cat` the file) before reporting success.
- Experiment 2026-12-20: task "create hello.py printing PI_OK, run it,
  report" finished in 27s, exit 0; independent re-run printed PI_OK.

## Scope and safety

- Runs with the user's permissions on his Pi. Scope exactly to the
  approved task. No secrets in task text, logs, or files.
- Free-tier quota is finite and shared; keep tasks small and do not
  fan out many parallel runs without the user's go-ahead.
- If the model stalls or errors, retry once in a fresh directory or
  switch model (`big-pickle` etc.) before declaring failure.

## Troubleshooting

- `opencode: コマンドが見つかりません` → PATH issue; full path.
- Broken pipe / empty output → foreground run; use the nohup pattern.
- SSH connect timeout → Pi may be off tethering or Tailscale
  reconnecting; check again in a few minutes, tell the user if it
  persists (Xperia tethering / Pi power are his side).
- Log stops growing, no end.txt → model stall; wait for the Pi-side
  `timeout`, then retry fresh.
