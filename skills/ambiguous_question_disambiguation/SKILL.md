# Ambiguous Question Disambiguation

## Spot an ambiguous message

- Treat a message as ambiguous when it has two or more plausible referents and each one would lead you to a different answer or action.

- Check the recent conversation and any attached source first and answer directly only when that context settles which referent the user means.

- Treat a single word with two common readings as ambiguous when the readings point to different things and the context does not pick one.

- Treat a bare alphanumeric code with no context as ambiguous between a product model number, a listing or order ID, and a part or charger number. Search the exact code first, and when that does not settle it, name those kinds as the candidates instead of offering choices that all assume one kind.

- Treat a product or service name shared by two or more distinct products as ambiguous when the message does not say which one, even when the question is a full sentence. A comparison anchor in the question does not settle it, because the user may be comparing the other product against that anchor.

## Ask one question before you answer

- Ask which thing the user means before you answer and name the two or three candidates in the question so the user can pick one.

- Ask in the language the user used and keep the question to one short sentence plus the candidates.

- Do not answer the likeliest candidate while you wait and do not start a consequential action on a guessed referent.

- Proceed with the candidate the user picks and use that referent for the rest of the turn.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- When the user answers with another short word that is also ambiguous, ask again rather than stacking a second guess on the first one.

- When the user says either candidate is fine, answer the candidate you can verify from a source and say which one you used.
