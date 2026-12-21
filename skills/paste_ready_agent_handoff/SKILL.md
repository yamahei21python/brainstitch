# Paste-Ready Agent Handoff

## Treat the receiving agent as context-free

- Assume the receiving AI, chat or machine has none of this conversation, none of your files and none of the material the user pasted here, unless the handoff itself carries it.

- Embed the full source material inside the single paste-ready text or file, verbatim when the task is to transform, publish or relay it, between clear start and end markers.

- Never write "the material below", "the attached memo" or "paste the source after this" and then leave the appending to the user. A handoff the user still has to assemble is not paste-ready, so do not call it that.

- When the source is too long for one message, deliver one file that contains the instruction and the source together, and say that the file is the thing to hand over.

## Write the instruction so it stands alone

- State the goal, the exact deliverable, the constraints and the completion report form inside the handoff, in the language the receiving agent should work in.

- Tell the receiving agent explicitly not to search its own workspace or the web for the source material when the embedded copy is the source, and not to summarise, rewrite or extend it when the task is faithful reproduction.

- Carry over every masking and exclusion the source already has, such as values replaced by placeholders, and instruct the receiver to check the output for those values before finishing.

- Name what to do when blocked, including stopping and reporting the exact error instead of silently switching to another service, location or method.

- Keep secrets, passwords and tokens out of the handoff text. Name where the receiver gets access through its own connection instead.

## Check before you hand it over

- Re-read the finished handoff as the receiver and confirm you could start from it alone, with the source present, the deliverable named and no reference to anything outside the text.

- Confirm the embedded source is complete by checking its first and last lines against the original, and that placeholders and links survived the copy.

- Present the handoff as one copyable block or one file, and keep your own explanation outside it short, so the user can copy exactly one thing.

## Offer the handoff when a step is blocked on access

- When one bounded step is blocked on an account, sign-in code or machine that only the user or another agent can use, offer a paste-ready instruction for that step early instead of asking the user for a code or secret in chat.

- Scope that instruction to the blocked step alone, name what the receiver must not do beyond it, and keep the rest of the task with you so the user only routes the one step they have to.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Use the commission-brief skill instead when the handoff is a research or experiment brief for an external agent, where acceptance criteria and source discipline are the hard part.

- When the user will run the receiving agent on a machine you can also reach, offer to do the task directly instead of writing a handoff, and write the handoff only when they still want to route it themselves.
