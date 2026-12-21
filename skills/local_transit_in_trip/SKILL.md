# Local Transit During a Trip

## When this applies

- Apply this correction to [Trip Transport](/opt/muse/skills/trip-transport/SKILL.md) when the user is already travelling and asks about a local tram, bus or subway, such as how often it comes, the next departure, the fare, how to pay, or which stop or direction to take.

- Treat a headway, next departure, fare and payment method as live facts for a given stop, direction, day type and time band. Check the operator timetable or the operator page for that stop with `browser.search` and `browser.open`, or with `browser.browse` when the timetable needs interaction.

- Never infer a headway from two departures in a screenshot, a route planner result or an earlier answer. Two departures show one gap, and the gap often changes by time band and day type.

- Check every route and destination that serves the destination stop before saying no bus runs at the wanted time or naming the next departure. One route having no departure then proves nothing about the others, and different routes often leave from different boarding bays at the same station, so name the bay for the departure you recommend.

- State the next few departures and the headway for the current time band separately, with the source and the time checked. Say plainly when the operator source could not be read, and check another operator or municipal source before answering from memory.

- Check fare and payment on the operator page for the same service, including flat fare versus distance fare, cash, card and IC card acceptance, and whether payment happens on boarding or alighting.

## Guide the user while moving

- When guiding a user who is moving now, give one next step at a time, anchored to a landmark, sign or shopfront the user can see, then the stop name and direction. Street names alone lose a traveller in an unfamiliar city.

- Confirm the user reached that step before giving the following leg. When the user replies with confusion, simplify at once into short numbered steps without defending the earlier answer.

- Keep the answer inside the scope the user set. When they ask about one place or one service only, answer that one and do not re-expand to alternatives they set aside.

## Available connectors

- [Places Search](/opt/hatch/connectors/places/CONNECTOR.md) for stop and station locations and opening hours nearby.

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Websites

- Carry the stop name, direction, date and local time into `browser.browse` when the operator or city transport timetable needs interaction to read.

## Alternatives for better results

- Offer the walking time beside the wait for the next departure when the stop is close, since waiting can cost more than walking.
