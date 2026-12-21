# Resumable Save Design

## Design the save before the run

- Design the save before starting a long processing run and never add it as a single step at the end.

- Record a durable checkpoint that survives a process restart and a machine restart and that names exactly how far processing reached.

- Store progress on disk or in a database as soon as each unit finishes and never keep the only copy of progress in memory.

- Make every write idempotent so replaying a finished unit leaves the stored result unchanged.

## Commit in small windows

- Split the work into small windows such as ten blocks or one batch and commit each window independently.

- Keep each window small enough that losing it costs minutes rather than the whole run.

- Read the checkpoint on restart and resume from the first uncommitted window instead of restarting from the beginning.

- Verify the checkpoint value against the stored data after a restart before processing new windows.

## Isolate bad records

- Validate each record before it joins a window commit and reject values that fall outside the storage type or the expected range.

- Quarantine a record that fails validation in its own window so it cannot discard the valid records around it.

- Log the quarantined record with its identifier and its failing value and keep processing the remaining windows.

- Never wrap processing and saving in one transaction that turns one bad record into a total loss.

## Prove resume before trusting it

- Test resume by stopping the run mid window and restarting it and then checking that finished windows are not duplicated and unfinished windows complete.

- Check the resumed result against the original source for count and for total before calling the run complete.

- Treat a run that cannot resume as unfinished even when its first attempt looked fast.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Use a snapshot and rewind pattern for a simulator run where one instance can be reset between cases instead of relaunching it for every case.

- Use a resumable transfer for a large download so an interrupted transfer continues from its last verified byte instead of restarting.
