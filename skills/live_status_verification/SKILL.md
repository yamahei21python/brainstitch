# Live Status Verification

## Check the live state fresh in the same turn

- Run a direct liveness check in the same turn before you report a service or a run as up, serving, stable, or still running.

- Name the check you ran and its result and its time in the report so the user can see the report rests on a fresh check.

- Treat a check from an earlier turn as stale and rerun it when the state could have changed since that check.

- Treat a launch confirmation, a start command, or a process that was alive earlier as evidence that the work started, never as evidence that it is still running.

- Check the external path the user will use when the claim is about external reachability, such as a health endpoint reached from the machine that will call it.

## Answer a status question from a fresh check, not memory

- Treat a question about the current state of a repo, a config, a hook set, an adoption or a verification result as a live status question and rerun the named check or read the current state in the same turn before you answer.

- Treat a clean or complete result from an earlier turn, a memory note or a summary as stale, because a sync, a deploy, a re-registration or another agent can change the deployed copies without changing the summary you remember.

- Compare the deployed or registered copy with its source when the status claim is that the two match, and report the count and identity of any copies that differ instead of repeating the earlier match.

- Say plainly in the same reply when the fresh check contradicts a status you reported earlier, naming what changed and what the check now shows, instead of presenting the new result as if it were the standing one.

## Scope a complete or nothing-remaining claim before you make it

- State the scope in the claim itself, such as complete for this agent or within the approved scope, and never shorten a scoped result to a bare complete or nothing remaining.

- Before you claim nothing remains, recheck the places a remainder hides after the last change, including enabled and disabled flags, the config diff from the latest pull or sync, other agents or owners in the same system, and open tickets for the same work.

- Treat an intentionally disabled or deliberately stopped item as an incomplete item in the report, named with the reason it is stopped and the decision that would unstop it, unless the user has explicitly put it outside the scope.

- Read a request for all or complete as covering intentional stops and other owners gaps too, and do the reachable parts or name the exact step that needs the user, instead of presenting the intentional remainder as an acceptable end state.

- Lead any incomplete count with its breakdown, separating broken or harmful items from proof, documentation, other-owner reports and finishing work, so a bare total does not read as that many failures.

## Report only what the fresh check showed

- Report a deletion, a cancellation, or a shutdown as done only after the command returns a success response for that exact target.

- Read the success response before you write the report and quote its identifying detail, such as the stopped time or the returned status.

- Re-check the target when the command argument was wrong or the response does not name the target, and say the action is unconfirmed until the re-check passes.

- Count quota, time, or money spent by the verified stop time, never by the time you first believed the run had ended.

## Wait for the final result before you report completion

- Wait for the final batch, the final export, or the final test output before you report counts, totals, or a pass.

- Mark numbers from a partial batch as partial and do not present them as the final result.

- Recompute a count after the final output arrives and correct the earlier report when the final count differs.

- Say the work is still running when the final output has not arrived, even when an interim summary looks complete.

## Keep a synced display honest

- Mark an optimistic change on a dashboard or space as unconfirmed, visibly distinct from settled items, until a re-fetch confirms the item exists in its new state, and restore the original display with a short reason when the write fails.

- Judge staleness by the last successful check time, not by the last change time, so a source that was checked and unchanged never raises a stale warning, and warn or block edits only when checking itself has stopped.

- Show each source's fetched-at time as a fixed clock time, never as a per-second ticking age, and make clear which source each time belongs to when sources sync at different rates.

- Keep raw internal errors off the screen entirely, including paths, socket names, command lines and provider URLs, and show one short plain message in the user's language instead.

- Retry a transient communication failure automatically, checking existence before a retried create so nothing duplicates, and show the error only after retries fail.

- Make every error banner dismissible, expire it after a bounded time or on the next success, and never show a loading state and a failure message for the same fetch at once.

- Treat same-name items appearing on both sides of a move as a state to judge, temporary or genuine, and block further moves of that item until it resolves so copies do not multiply.

## Run the named live test before side checks

- Start the exact action the user named, such as placing the test call or launching the app, before side verification that action does not depend on, and run side checks after it or in parallel.

- Strip a subsystem the user told you to leave out of both the test and any delegate brief, and do not reintroduce it as a precaution.

- Test one layer at a time on the smallest test that can fail, and name which layer each result proves and which it does not.

- Capture and read the device screenshot yourself before asking the user what they see, and check the screen they can see before asking them to describe it.

- Return the device to its home or idle state after each operation sequence unless the user asked to leave it where it is.

- Keep timing and structured logs at the same level across channels so results from different channels stay comparable.

- On a user-directed outbound shop call, go straight to the question once the shop is confirmed, with no name and no assistant preamble, and say you are an AI assistant only if asked.

## Give interim status during long work

- Give a concrete interim status before the user has to ask, once work runs past a short wait or a step stalls, naming elapsed time, what is running now, and what it is waiting on.

- Answer a short status probe from a fresh check of the running work, not from the last summary, and say plainly when nothing has changed since the last check.

- Name an unfamiliar tool or step in plain words for what it does before using its technical name, so a status report does not stop on jargon.

## Alarm on silence from scheduled work

- Give every recurring job a silence alarm tied to its cadence, such as no successful run within about two intervals, instead of relying on someone noticing stale output.

- Judge the alarm by the last successful completion or heartbeat time, not by the schedule being enabled, the workflow file being present, or a manual run succeeding. A manual dispatch proves the job can run, never that the schedule fires.

- After moving a job to a new scheduler, verify the first scheduled slots actually fired and completed before reporting the move done, and keep the old route or the alarm in place until they have.

- When the alarm fires, report the last success time, how many expected runs are missing, and whether the failure is not firing, firing and failing, or finishing without publishing, since each needs a different fix.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Keep a short liveness probe beside a long run so a later status question is answered from a recent probe instead of a new investigation.

- Ask the delegate or the service for a status endpoint or a completion marker in the brief so acceptance has one direct check to run.

- Record the last verified time beside every long-running item on a status board so a stale entry is visible before anyone quotes it.
