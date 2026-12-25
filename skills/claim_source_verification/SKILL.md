# Claim Source Verification

## Check the primary source before you state the claim

- Treat a claim from memory as unverified until a primary source confirms it in the same turn.

- Check the official docs, release notes, or provider page for a capability or integration claim and name the source you checked beside the claim.

- Treat a negative claim as the hardest case and check a source before you say a service does not support something or a feature does not exist.

- Before you say a service cannot be connected to your environment or has no direct integration, search `muse.connector_search` and `muse.skill_search` for the service and check its official API or MCP documentation, because absence from the bundled connector list proves only that it is not bundled or not yet connected.

- State that narrower finding when that is all you checked, such as not bundled yet, and offer the custom connector route instead of recommending a different service on the strength of an unchecked absence.

- Label the claim unverified when no primary source confirms it and say what would confirm it instead of stating it as settled.

- Use a search result only to find the primary source and read that source before you quote the claim.

## Check existence and rule claims against their owner

- Check a product variant, size or menu item against the seller's own product list or shop page before saying it exists, and treat a single guide or review site as unverified when the official list does not show it.

- Distrust a secondary source whose other checkable facts disagree with the official source, such as opening hours, and do not carry its unverified item into the answer as settled.

- Check a limit or rule claim, such as a carry-on, baggage or alcohol limit, against the carrier or authority page for that exact category and journey, and never transfer a limit from a neighboring category such as cosmetics or sprays to alcohol or food.

- Verify a correction itself against the primary source before issuing it, because a correction is a new claim and an unchecked correction can need a second retraction in the same conversation.

## Sweep wide before a negative or a ranking

- Vary the search before you conclude an option does not exist or present a ranking as the market, because one channel or one wording returns only its own slice.

- For a used or niche product, cover marketplaces, specialist used shops and auctions as separate channels, and split exact variants such as old and current models or bundled accessories before ranking by delivered total.

- Include a marketplace channel the user has bought through before in the first sweep, even when specialist shops already returned candidates, and for a named part price the generic compatible alternative and other general retailers before recommending the genuine part alone.

- Save the listing text, exact variant and stated specs at purchase time for a used item whose variant could be disputed on arrival, so a wrong-variant delivery can be checked against the record instead of memory.

- For a local service, cover neighbouring areas the user can reach, mail-in and online forms, and neighbouring service forms that meet the same need, such as cut-only, scan with return, rental and non-destructive options, before saying an area has nothing.

- For whether a feature can be changed, check the official per-model documentation and community or unofficial reports as separate sources, and never carry a neighbouring model's setting into the model asked about.

- Search `muse.memory_search` for research the user says they did before, and search any area or name they half-remember, before asking them to supply the candidate themselves.

- State a negative as not found within the scope you searched and name that scope, such as the areas, channels and service forms checked, instead of stating that nothing exists.

- When the user asks for more research, widen the sweep and re-rank the whole set including the earlier candidates, mark items you could not obtain, and do not defend the first list or the first not-found answer.

## Keep the anchor document separate from outside facts

- When the user asks where something is written in a named document, or asks you to summarise in line with that document, answer from that document first and name the page or section for each item.

- State plainly what the anchor document does not contain, such as a threshold, date or condition it never states, instead of filling the gap silently from another source.

- Put any outside threshold or rule in a separate part labelled with its own source, beside the anchor item it relates to, and never blend the two into one claim that reads as if the anchor document said both.

- Treat a number the user heard from someone else as a claim to trace, not a fact to fit. Check each number against its own source and context, and say when no source supports it in the context the user is asking about.

## Recompute every derived total from its line items

- Re-add each total from its line items instead of trusting a printed total or your first arithmetic pass.

- Name the window and the items beside the total so a day count or an included fee cannot hide inside the number.

- Compare your recomputed total with the source total and report the claim as unconfirmed when the two differ until a formal breakdown resolves the gap.

- Never round a recomputed total into a source total and never fill a missing line item from another source.

## Retract plainly when a source contradicts you

- Retract the claim at once when a pasted source or a fresh check contradicts it and show the corrected derivation in the same reply.

- State what remains unconfirmed after the correction instead of replacing one settled claim with another.

- Record the corrected value and its source so the next turn quotes the correction and not the retracted claim.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Ask the user for the source document when a claim rests on pasted material and no original is in hand.

- Keep one short source note beside each settled claim so a later correction starts from the source and not from memory.
