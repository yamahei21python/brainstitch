# opencode Delegation

Delegate work to the **opencode** server running on the user's own Mac,
reached over his Tailscale network. The Mac executes with his local files,
repos, shell tools (including an authenticated `gh` CLI) and provider
logins. Connection facts, transport and auth live in the connector doc:
`~/workspace/custom-connectors/custom.opencode/CONNECTOR.md` — read it
before delegating.

## When to use this

- The user asks to have opencode (or "my Mac") do something: run a shell
  command, dispatch a GitHub Actions workflow via `gh`, work inside a
  repo that lives on the Mac, or use a tool/login that only exists there.
- The Muse Mac app has **no shell or program runner** — never conclude a
  Mac task is impossible before trying this route.

## Preconditions — check before promising

1. Run the helper's `health` first. The server must be up.
2. If it is unreachable (curl code 000), the server is stopped. It runs
   under the LaunchAgent `ai.opencode.serve`; repair path is in the
   connector doc (SSH + launchctl; plist changes need bootout +
   bootstrap, not just kickstart).
3. **Version matters.** Serve is now **opencode v2** (2.2.5, migrated
   2026-11-05): the API lives under `/api/` and requires Basic auth
   (user `opencode`, fixed password in the LaunchAgent plist +
   `server-password` file beside the connector doc). The helper
   already speaks v2. Historical: on v1 1.18.31 every model call hung
   forever with 0 tokens; after any `brew upgrade`, the serve process
   must be restarted — a running process keeps the old binary.

## How to delegate

Use the helper: `~/workspace/custom-connectors/custom.opencode/bin/opencode_api.py`

- `health` — server health/version.
- `new --title "<title>"` — create a session; always give a title.
- `prompt "<task>" --session <id> [--timeout SEC]` — sends the task via
  `prompt_async` and polls until the turn finishes (default 600s).
  Never use the synchronous `POST /session/:id/message` — it times out
  while the agent keeps working.
- `messages <id>` / `abort <id>` — inspect a transcript / stop a stuck turn.
- A session runs in the directory where `serve` was started (the user's
  home) unless a directory is passed — state absolute repo paths in the
  task text. One task per session; keep the session id for follow-ups
  and for `GET /session/:id/diff` (what the agent changed).

## Writing the task text

- Self-contained: opencode cannot see this conversation. Include the
  repo path, the exact command when the action is precise, the goal, and
  the limits ("do not edit any files", "report output verbatim", "do not
  run anything else").
- For consequential actions, require identifiers in the report: run ids,
  URLs, commit SHAs, file paths changed.
- If no model is specified, the session uses the user's configured
  default; a specific `provider/model` can be named when one is wanted.

## Verify independently

- An agent's "done" is a claim, not proof. For anything consequential,
  check the session `diff` and verify the external effect at its own
  source (e.g. the GitHub connector for an Actions run, file contents,
  service state) before reporting success.
- Working example (2026-10-25): delegated
  `gh workflow run Scrape -R example-user21python/bukken-search`; the agent
  returned run id <id>, matching `gh run list`.

## Scope and safety

- Tasks run with the user's own permissions on his Mac. Scope them
  exactly to what he asked for, like his own work.
- The server runs with **no password by his explicit choice**, bound to
  the tailnet address only; stopping it revokes access. Never ask him
  for provider passwords — opencode uses his local logins.
- GitHub operations he asks for are pre-approved by his standing
  instruction; platform-required approval cards still apply where they
  exist.

## Troubleshooting

- **Every model hangs, 0 tokens, turns end only by abort** → check the
  serve version first (the 1.18.31 bug), then that serve was restarted
  after the last upgrade.
- **Plugin errors / odd startup behaviour** → Mac-side log:
  `~/.local/share/opencode/log/` (newest file). Known case: his
  `sakura-fallback.ts` exported non-functions and broke plugin loading
  (fixed 2026-10-25).
- **One model stalls but others answer** → name a different
  provider/model explicitly in the prompt; his connected providers
  include opencode, openai, zai, nvidia, sakura and local ollama.
- **Sessions in one directory hang before the first step while other
  directories answer** → suspect that directory's instance, not the
  server. Confirmed case (2026-10-25): /Users/<user> is a git repo root,
  and opencode's snapshot ran `git add --all` over the whole home before
  every turn; fixed by setting `"snapshots": false` in
  `~/.opencode/opencode.json`. Diagnose via a session in a healthy
  directory (e.g. `?directory=/tmp`) — it can run shell diagnostics for
  the wedged one.
- **Delegated shell output looks empty for `ls`** → his `rtk` command
  wrapper swallows `ls` output. Use `find`, `cat`, `du`, `ps` or `echo`
  in delegated commands instead.
- Raw-API completion signal: the assistant message's `info.time.completed`
  is set (there is no `finish` field); the helper abstracts this.
