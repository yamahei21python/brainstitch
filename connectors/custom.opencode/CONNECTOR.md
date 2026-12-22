# opencode (user's Mac, via Tailscale)

Delegate coding tasks to the **opencode** server running on the user's own
Mac. The server executes with the user's local files, repos and provider
logins; Muse assigns tasks and reads results over the tailnet.

## Setup (v2 migration verified 2026-11-05)

- **opencode v2.2.5** (`opencode-v2` Cellar; the Mac was brew-upgraded
  from 1.19.4 on 2026-11-05 and the delegation stack was rebuilt for v2
  the same day at the user's instruction). v1 API paths are gone.
- **Auth is now mandatory**: v2 serve requires HTTP Basic auth, user
  `opencode`, with a FIXED password set via `OPENCODE_SERVER_PASSWORD`
  in the LaunchAgent plist's `EnvironmentVariables`. Without the env
  var, serve generates a random password per start and prints it to
  its log — do not rely on that. The same password is stored for the
  VM-side helper/probe in `server-password` next to this doc
  (chmod 600, read at call time, never printed).
- **plist edits need `launchctl bootout gui/<uid>/ai.opencode.serve` +
  `launchctl bootstrap gui/<uid> <plist>`** — `kickstart -k` alone keeps
  the cached job definition and ignores plist changes (bit us once).
- v2 API shape: everything under `/api/`; most responses wrap payload
  in `{"data": ...}`; health = `GET /api/info` (ServerInfo, no
  envelope); sessions `GET/POST /api/session`; prompt =
  `POST /api/session/{id}/prompt` with `{"text": ...}` (model is set
  on the session: create body `model` or `POST /api/session/{id}/model`
  with `{"model": {"providerID": ..., "id": ...}}`); messages =
  `GET /api/session/{id}/message` (flat objects, `type` discriminates
  user/assistant/idle; an assistant turn is complete when
  `time.completed` or `finish` is set; text lives in `content[]`
  parts of type `text`); abort = `POST /api/session/{id}/interrupt`;
  diff = `GET /api/session/{id}/diff`; the full spec is served at
  `GET /openapi.json`. Unknown paths fall through to the web UI
  (HTML, HTTP 200) — never mistake that for an API response.
- Zen (provider `opencode`, e.g. big-pickle) hit its free-usage limit
  (429) on 2026-11-05; the watchdog probe therefore completes against
  `google/gemini-3.5-flash-lite` instead.

## Setup history (v1, verified 2026-10-25)

- This VM is joined to the user's tailnet (`<tailnet>`) as the
  device `muse` (VM tailnet IP <tailnet-ip>). Joining was approved by the
  user in chat; `tailscale down` on the VM or removing the device in his
  console revokes it.
- On the Mac (tailnet name `<mac-host>`, <tailnet-ip>), serve runs under a
  LaunchAgent (`ai.opencode.serve`, plist at
  `~/Library/LaunchAgents/ai.opencode.serve.plist`, logs at
  `~/Library/Logs/opencode-serve*.log`): starts at login, KeepAlive
  restarts it on exit. Manual fallback command (full path required —
  bare `opencode` can resolve to an old keg):
  `OPENCODE_SERVER_PASSWORD=$(/usr/libexec/PlistBuddy -c "Print :EnvironmentVariables:OPENCODE_SERVER_PASSWORD" ~/Library/LaunchAgents/ai.opencode.serve.plist) /opt/homebrew/bin/opencode serve --hostname <tailnet-ip> --port 4096`
  (v1 was 1.19.4, pinned with `brew pin opencode`, health at
  `GET /global/health` — all superseded by the v2 setup above.)
  After every `brew upgrade`, the serve process MUST be restarted — the old
  process keeps the old binary and (at 1.18.31) hangs on every model call.
- His opencode config sets `"snapshots": false` globally
  (`~/.opencode/opencode.json`) because /Users/<user> is a git repo root
  and snapshot's `git add --all` over the whole home wedged every
  home-instance turn. Undo/revert features are therefore off everywhere;
  do not re-enable snapshots until the home git repo is cleaned up.
- v1 ran with **no password, by the user's explicit choice** (tailnet-only
  exposure). v2 makes a server password mandatory, so since 2026-11-05 a
  fixed password is set as described above; exposure is still tailnet-only
  (Mac tailnet address + this VM), and stopping the server still revokes
  access immediately.

## SSH repair path (since 2026-10-25)

Remote Login is enabled on the Mac with a hardened sshd (drop-in
`/etc/ssh/sshd_config.d/100-hardening.conf`, config values verified via
`sshd -T`): pubkey-only, no root, `AllowUsers <user>`. NOTE: macOS sshd is
launchd socket-activated, so `ListenAddress` does NOT bind it — port 22
listens on ALL interfaces (LAN included). The actual access control is
the key restriction: his authorized_keys line for Muse's key
(`~/.ssh/id_ed25519`, comment `<key-comment>`) carries `from="<tailnet-ip>"`,
so the key only authenticates from this VM. (Port visibility on the LAN
remains; hiding it would need a pf anchor or Tailscale SSH — considered
and deferred by the user.)
Use the wrapper `~/workspace/bin/ssh-mac '<cmd>'` — it carries the
proxy CONNECT helper and explicit key/known-hosts paths (the exec user
is root, so plain `ssh <mac-host>` reads the wrong config). Serve is managed by
launchd: repair = `ssh-mac 'launchctl kickstart -k gui/<uid>/ai.opencode.serve'`.

A watchdog hook (`opencode-watchdog`, every 300s) runs a semantic probe
(real model completion via `~/hooks/scripts/opencode_probe.py`); on
failure it kickstarts serve over SSH (min interval 15 min), re-probes,
and wakes the agent in the originating chat only if repair fails or SSH
is unreachable (once per incident). State and failure log live under
`~/hooks/state/opencode-watchdog/`.

## Transport

Ordinary networking does not reach the tailnet. Every call must go through
the runtime HTTP proxy with its port changed to 3130
(`"${HTTPS_PROXY%:*}:3130"`), computed from the environment at call time —
never persist the proxy URL, its token rotates between shells. The first
request to the Mac's address needed its own user approval (granted
2026-10-25).

## Helper

`bin/opencode_api.py` (reads the server password from `../server-password`):

- `health` — server info/version (`GET /api/info`).
- `sessions` / `new [--title T]` — list/create sessions. A session runs in
  the directory where `opencode serve` was started (the user's home dir)
  unless the API caller passes a directory; prefer stating the target repo
  path in the task text.
- `prompt <text> [--session SID] [--model PROVIDER/MODEL] [--timeout SEC]` —
  sends a task with `POST /api/session/:id/prompt` and polls messages
  until the assistant turn finishes (default timeout 600s). Prints the
  final assistant text as JSON.
- `messages <sid>` — dump a session transcript.
- `abort <sid>` — stop a stuck turn (`POST /api/session/:id/interrupt`).

Raw API equivalents: `POST /api/session`, `POST /api/session/:id/prompt`,
`GET /api/session/:id/message`, `POST /api/session/:id/interrupt`,
`GET /api/session/:id/diff` (what the agent changed).

## Caveats

- Do **not** use the synchronous `POST /session/:id/message` for real tasks:
  it blocks until the turn ends and a slow model makes the HTTP call time
  out while the agent keeps working. Always `prompt_async` + poll.
- RESOLVED 2026-10-25: with serve on 1.18.31, NO model call ever completed
  (7 models across cloud + local Ollama, 0 tokens, hang until abort) —
  the old serve build was the cause, not models/title-gen/network. The
  user upgraded to 1.19.4, restarted serve with the fixed full-path
  command above, and also fixed his `sakura-fallback.ts` plugin (removed
  non-function exports so the plugin loads; the earlier
  "Plugin export is not a function" ERROR is gone). Verified end-to-end
  from this VM afterwards: big-pickle replied `DELEGATION_OK` in ~5s
  (his own checks: big-pickle 6.4s, sakura/gpt-oss-120b 1.7s). If turns
  ever hang uniformly again, check the serve version first.
  Note the API's assistant messages have no `finish` field; completion is
  `info.time.completed` being set (with `info.error` on failure/abort).
- Tasks run with the user's permissions on his Mac and can edit his files.
  Treat delegated tasks like the user's own work: state the repo, the
  goal and the limits in the task text, and check `diff` afterwards.
