# Free Tier Quota Budgeting

## Estimate the batch before you start

- Count the calls the batch will make before you start it and write that count beside the batch size.

- Check the current daily limit for each model and lane you plan to use in the connector doc and in memory before you rely on a number.

- Treat a limit you cannot verify as unknown and ask the user or check the provider page before you size the batch.

- Compare the call count with the quota left today and do not start a batch that needs more calls than remain.

## Split the work across days and lanes

- Split a batch that exceeds one day of quota into dated chunks that each fit inside one day and name the finish day for each chunk before you start.

- Use a second lane only when it has its own separate quota and name the lane and its remaining quota beside the split.

- Checkpoint progress after each chunk as resumable_save_design teaches so a quota stop loses at most one chunk.

- Tell the user the split and the expected finish day before you start the first chunk.

## Stop cleanly on a quota error

- Stop the batch at the first quota error instead of retrying it in a loop and record how far the batch reached.

- Keep the finished chunks and their checkpoint and list the unfinished items so the next run resumes from the checkpoint.

- Wait for the quota reset or move the remaining work to a lane with quota left and tell the user which one you chose.

- Do not start another large job on the same lane on the same day after a quota error.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Use Muse vision or a local model for the overflow when the work fits that route and the free lane is exhausted.

- Ask the user before you spend a paid or premium lane on overflow so a free limit does not silently become a paid cost.

- Shrink the batch or lighten the first request when the first call is large enough to risk a slow start.
