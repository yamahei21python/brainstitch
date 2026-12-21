# Cron Creation Policy

Use this skill before creating, changing or migrating any scheduled job for the user, whether it is a Muse cron, a Hook or a plain script timer on the Muse VM. The user pays for agent crons out of the same usage allowance as conversation, and he has asked for this policy after a full audit of his jobs on 2026-10-26.

## Know what each mechanism costs

- Treat an agent cron (execution kind agent) as the expensive option. Every run starts a background agent that reads the job body and reasons, so it draws on the user's subscription usage allowance even when it ends in silence and sends nothing.

- Treat Hook polling scripts and plain script execution as free of Muse usage. A script that calls an outside API such as Gemini or OpenAI spends that provider's quota instead, never the Muse allowance.

- Treat an artifact-owned schedule with execution kind space_action as agent-free. It invokes a published artifact action directly, so use it for silent artifact refreshes instead of an agent cron that only calls the action.

## Choose the mechanism before writing anything

- Ask first whether every run needs an agent's judgment. If the work and its reporting decision can be expressed as commands, exit codes, grep patterns, counts and thresholds, do not create an agent cron.

- Use a plain script timer (systemd or an equivalent launcher) when the job is one deterministic command and its result needs no Muse chat report, or the pipeline delivers itself, for example a job that sends its own Telegram message.

- Use a Hook supervisor when a deterministic command must run on a schedule and only exceptions should reach the user in chat. The Hook script starts the command and wakes an agent only on failure or on a defined event such as a banned entry or a new record.

- Use a Hook checker when nothing must be executed and the job only inspects local files, logs, a database or a public API. The script computes the metrics, stays silent while they are healthy and wakes an agent with the numbers when a threshold is crossed.

- Use an agent cron only when a run itself needs judgment or access a Hook cannot have. Working examples are reading and summarising new mail, diagnosing free-form failure logs and proposing a fix, deciding whether a verified phase may advance to a consequential write, browser work, and one-off runonce tasks that are agent work in themselves.

- Keep an agent cron when the user wants a chat report on every run including successes. A Hook can only save usage if success may stay silent, so name that trade-off and let the user choose before changing the reporting rule.

- Check whether detection needs credentials before promising a Hook. Hook scripts run without secrets and without connector credentials, so detection must work from local files or public endpoints, while a woken agent may then use credentialed tools for the diagnosis.

## Build a Hook supervisor or checker

- Write the script under `~/hooks/scripts/` with `#!/usr/bin/env bash` and `source "$HATCH_HOOK_RUNTIME"`, keep its state under `~/hooks/state/<id>/` and end every run with exactly one `silent` or `wake` call.

- Pin the timezone as the first line after the runtime source, for example `export TZ=Asia/Tokyo`. Hook scripts run in UTC, and every `date` calculation inherits that until the script overrides it.

- Launch long commands detached with `setsid`, record start, finish and exit code in state files, and write the child pid to a run.pid file so later polls can see that a run is still in progress and stay quiet.

- Guard against overlap. Check the pid file with `kill -0` before launching, treat a lock SKIP from the wrapped program as a silent success, and prefer programs that hold their own flock.

- Report a finished run exactly once. Compare its finish time against a reported marker in state, build the wake payload from the exit code and the log evidence, and write the marker before calling `wake`.

- Compute the slot of the day from the local date and the job's clock time, launch only inside a window after the slot (12 hours is the proven default), and mark a slot older than the window as handled instead of backfilling stale work.

- Set the delivery explicitly to the chat the job's reports belong to. A Hook created in a different chat otherwise reports there.

- Put the reporting rules into the wake prompt, not the script. Name what the woken agent must report for each payload case, carry over the original job's prohibitions such as no re-runs and no code, database or env edits, and state that fixes stop at diagnosis unless the user has approved more.

- Keep thresholds faithful to the original job's intent and write the numbers into the script as constants. When early data is partial by design, for example a patrol that started mid-day, gate the affected check to the first full period instead of letting it false-alarm.

## Survive first enable and staged transitions

- Baseline the hook on its first live poll when today's slot has already passed and another mechanism covered today. Write the handled marker for today and stay silent, so enabling a hook never re-reports or duplicates a run that already happened.

- Gate activation by date when a migration is staged. Store the first slot the hook may handle as an epoch constant in the script and stay silent before it, which lets a hook be built and enabled today while the old cron still owns tonight's run.

- Pair a staged activation with a one-off transition job when the old cron must be switched off later. Give the transition job a runonce agent cron that verifies the old mechanism's last run, disables the old cron only on success, confirms the hook is enabled, and reports either way.

- Disable a migrated cron instead of deleting it. A disabled definition costs nothing and stays available as a fallback while the hook proves itself.

## Test both directions before enabling

- Run `bash -n` on the script, register the hook disabled with `hooks.add`, then run `hooks.dry_run` and read the decision and reason before calling `hooks.enable`.

- Verify the wake path, not only the silent path. Exercise it with a test copy of the script that uses its own state directory, planted state files and fake inputs, or with real current data that already meets a wake condition, then remove the test hook, its script and its state.

- Respect dry runs. In dry mode the script writes no state that would consume a detection, launches nothing and reports what it would do, following the pattern of the existing hooks.

- Check the first live polls afterwards in the hook log. Confirm the reasons match the design, for example baseline initialised, slot skipped as stale or a clean finish marked as reported, and confirm the old cron shows disabled in `cron.status`.

## Write an agent cron only when it earns its cost

- List existing jobs with `cron.list` before adding one, and reuse or update an existing job instead of creating an overlap.

- Make the body self-contained. State the exact command or check, where its output lives and how to isolate this run's segment, the delivery rule for each outcome (success, warning lines, failure), the prohibitions, and the stop condition.

- Set the owner to the goal that the job serves when one exists, and read back the resolved next run time and timezone before telling the user it is set.

- Give finite jobs an ending. State the done flag, the date after which the job reports once and disables itself, or the event that completes it, inside the body.

- Replace agent polling with a single follow-up when an outside system is merely slow. A runonce re-check after a realistic delay costs one run, while a Hook checker that re-polls silently and wakes only at its deadline costs none.

## Handle plain systemd timers with suspicion on this VM

- Keep the canonical unit files under persistent home storage and treat `/etc/systemd/system` as a cache. Units installed there were wiped by VM replacements in the NotebookLM keepalive case and had to be reinstalled from the home copies.

- Verify a timer twice. Confirm that it is listed and then that its work is actually advancing, for example a log file whose timestamps keep moving, because an installed unit alone proves nothing in the guest's minimal systemd setup.

- Prefer the Hook launcher pattern for jobs that must survive a VM replacement, because saved Hook definitions are restored by the runtime while plain timers are not.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.
