# Email Liaison With Another Agent

## When this applies

- Apply this correction to [Email](/opt/muse/skills/email-management/SKILL.md) when the user asks you to hand work to another Muse or agent by email, such as publishing, checking or building something on their side.

- Send a short first message that states the outcome wanted, the one deliverable to return, and any redaction the user set. Do not paste a long memo, report or document body into that first message, since a long pasted body can stop at the receiving side safety check and leave the request unread.

## Hand over the material

- Give the receiving agent a way to reproduce the material instead of the material itself. Name the sources to check, the search or lookup method for each claim, and what a correct result contains, in a follow-up message once the short request is through.

- Send source links the user approved for the liaison in their own short message. Keep that private liaison separate from any public output, and restate in the same message which values must stay out of the public output, including values hidden inside a link itself.

- Split anything that must go as text into short numbered parts and wait for the receiving agent to confirm each part arrived before sending the next. Treat a report that a message stopped at a safety check as a reason to shorten and resend, never to resend the same long body.

## Ask once, in the thread in use

- Before asking the user to approve counterpart-agent work that arrived by mail or another channel, check whether the same work is already being driven in another chat. List recent chats with `chat.list` and read the overlapping one with `chat.read_messages` before repeating the ask.

- When the user is already approving or steering that work in another thread, do not ask again in this one. Carry the decision from the thread in use and report the outcome there.

- Check the latest counterpart report before re-asking a decision you already put to the user. When the counterpart has since resolved it or the decision was made elsewhere, report that outcome instead of asking again.

## Verify the result

- Open the returned deliverable yourself and check it against the request before reporting success. Confirm the redacted values are absent, including in links, and flag any leftover liaison text that reached the public output.

- Report what you verified and what still needs the user to decide, such as removing leftover liaison text. A reply claiming the work is done is a lead to check, not the check itself.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

### When available

- These connectors depend on the user's channel or devices. `muse.connector_search` shows which ones this session has.

- [Muse Mail](/opt/hatch/connectors/muse_mail/CONNECTOR.md) for sending liaison mail from Muse's own mailbox and reading the reply.

## Alternatives for better results

- Ask the user to instruct the other agent directly when repeated short messages still do not get through, and say plainly that the liaison route is the blocker.
