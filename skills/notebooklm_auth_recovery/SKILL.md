# NotebookLM Auth Recovery (ene)

Use this skill when the NotebookLM authentication **seed itself** has expired for the ene / meti-shingikai-auto-podcast system (Energy Audio). Signals: `~/nblm-vm/refresh.log` shows `exit=1` with `Authentication error: Authentication expired or invalid`, the Daily fails at "Set NotebookLM Language to Japanese", or the ene-keepalive-heal hook reports a keepalive_stale event whose cause is auth expiry.

Do NOT use this for fallen systemd timers: that is a different failure. The ene-keepalive-heal hook reinstalls nblm-refresh / nblm-secret-sync automatically; only the seed expiry needs the user.

## Facts

- Account: **user@example.com** (Muse-dedicated Google account; pseudonym 佐藤健太). Its password is in the Secure Vault as a saved google.com login — never ask for it in chat, never handle the value.
- The VM copy of the auth state is the master: `~/.notebooklm-kenta/profiles/default/storage_state.json` on Muse's VM (chmod 600), refreshed every 20 min and synced hourly to the GitHub secret `NOTEBOOKLM_AUTH_JSON`. NEVER run refresh against the Mac copy; the chain forks.
- The login can only be done on the user's Mac: the VM is headless, the password can only be entered through the vault/browser flow, and the CLI launches its own Chrome window and captures the session from it. Signing in in an ordinary browser tab does not save anything.

## Step 1 — Ask the user to re-login, with everything in one message

Always present the URL, the account email and the command **together** (the user explicitly asked for this format), plus the note that he must sign in in the Chrome window the command opens:

- ログインURL: https://notebook.google.com/
- アカウント: user@example.com
- コマンド (Mac terminal; full path required, `notebooklm` is not on PATH and `~/.local/bin` does not have it):
  `NOTEBOOKLM_HOME=/Users/<user>/.notebooklm-kenta /Users/<user>/Myproject/ene/notebooklm-podcast-lab/.venv/bin/notebooklm login --browser chrome`

## Step 2 — Verify the capture on the Mac BEFORE transferring

Via SSH (`~/workspace/bin/ssh-mba`), read only the cookie **names** of `/Users/<user>/.notebooklm-kenta/profiles/default/storage_state.json` (never print values). Recovery requires `__Secure-1PSIDTS` to be present.

Known failure mode (hit twice on 2026-10-29): the capture "succeeds" but contains no PSIDTS, and the VM refresh then fails with `Missing required cookies: __Secure-1PSIDTS`. Cause: the tool's persistent browser profile held a stale session whose PSIDTS Chrome had already purged, so no fresh sign-in happened and nothing new was minted. Re-running the same login changes nothing.

Remedy: rename the stale profile and state aside via SSH (reversible), then have the user repeat Step 1 as a **complete fresh sign-in** (email + password + any identity verification, until the NotebookLM UI appears):

```
cd /Users/<user>/.notebooklm-kenta/profiles/default
mv browser_profile browser_profile.stale-<YYYYMMDD>
mv storage_state.json storage_state.stale-<YYYYMMDD>.json
```

## Step 3 — Move the verified state to the VM and prove it

1. Transfer via SSH base64 into the VM master path, `chmod 600`. Keep the previous VM file as `storage_state.json.dead-<YYYYMMDD>`.
2. On the VM, with proxy env set (`HTTP(S)_PROXY=http://hatch-egress-proxy:3128`, both cases, and `NO_PROXY`/`no_proxy` sanitised to `localhost,127.0.0.1` — the bare-IPv6 default breaks httpx) and `NOTEBOOKLM_HOME=/home/<user>/.notebooklm-kenta`:
   `~/nblm-vm/.venv/bin/notebooklm auth refresh` → expect `ok refreshed:`.
3. `~/nblm-vm/.venv/bin/python ~/nblm-vm/sync_secret.py --force` → expect `SYNCED`.
4. Dispatch the `test_auth.yml` workflow (PAT helper: `python3 ~/workspace/custom-connectors/custom.github-cli/bin/github_api.py dispatch example-user21python meti-shingikai-auto-podcast test_auth.yml --ref main`) and confirm `completed success`.

Only then report recovery to the user, including that the next scheduled Daily will run on the new auth.

## Never

- Change the account password or "sign out of all sessions" — it kills the NotebookLM session instantly.
- Print, copy or store cookie values, the password, or any secret; names, timestamps and hashes only.
- Refresh or log in against the Mac copy outside this procedure's fresh-login step.
