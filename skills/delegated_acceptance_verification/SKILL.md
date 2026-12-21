# Delegated Acceptance Verification

## Reproduce every number before you trust it

- Recompute each number the delegate reports from the delegate outputs and the raw data instead of copying the number into a spec or a report.

- Ask for the derivation script and the data it ran on when a number has no script or data behind it and treat the number as unconfirmed until the script runs and reproduces it.

- Re-add every total from its line items instead of trusting a printed total and check that each subtotal uses the same items the total claims to cover.

- Check which subset each number describes and name that subset in your own words before you quote the number so a rate for one group never stands for another group.

- Check that compared numbers share the same baseline and the same conditions and label any comparison that mixes engines or conditions as not comparable until you rerun it on one baseline.

- Check whether a number moves when its definition changes and record the definition beside the number when the value depends on it.

- Do not choose a threshold on the same test set you score it on and prefer a threshold from principle or from an earlier set with the test set held back for final scoring only.

## Reproduce a defect before you return the work

- Reproduce a reported defect under identical inputs and identical seed data before you return delegated work for it and record the seed and the inputs you used.

- Treat a defect that does not reproduce as a possible error in your own acceptance setup first and rerun it with the canonical seed before you call it a delegate error.

- Compare the seed and the registry your acceptance used against the canonical seed and registry when a count or a value differs and fix your own setup before you report a loss.

- Return a defect only after a controlled rerun shows it on the canonical inputs and withdraw the return promptly when a later controlled rerun shows your own setup caused it.

## Run the real path, not a shortcut check

- Rerun the delegate result through the real pipeline or the real entry point instead of accepting a research script or a monkeypatch as proof on its own.

- Open the successor module before you judge whether an old bug is fixed and mark the item as needing investigation when the old file is absent instead of calling it still broken.

- List every deletion target as a full path with import evidence before you delete code and refuse a deletion whose path is ambiguous or whose target is a live module.

- Keep the acceptance check separate from the delegate claim by writing down what you reproduced yourself and what you only read in the delegate report.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Ask the delegate to attach the derivation script and the outputs beside every number in the deliverable so acceptance is a rerun instead of a reread.

- Freeze the final test set and pre-register thresholds before tuning starts so later scores measure the change instead of the selection.

- Bring in a second reader for totals and baselines when the numbers will enter a spec because a fresh addition catches errors a first pass misses.
