# Local Transit During a Trip

## When this applies

- Apply this correction to [Trip Transport](/opt/muse/skills/trip-transport/SKILL.md) when the user is already travelling and asks about a local tram, bus or subway, such as how often it comes, the next departure, the fare, how to pay, or which stop or direction to take.

- Treat a headway, next departure, fare and payment method as live facts for a given stop, direction, day type and time band. Check the operator timetable or the operator page for that stop with `browser.search` and `browser.open`, or with `browser.browse` when the timetable needs interaction.

- Never infer a headway from two departures in a screenshot, a route planner result or an earlier answer. Two departures show one gap, and the gap often changes by time band and day type.

- Check every route and destination that serves the destination stop before saying no bus runs at the wanted time or naming the next departure. One route having no departure then proves nothing about the others, and different routes often leave from different boarding bays at the same station, so name the bay for the departure you recommend.

- State the next few departures and the headway for the current time band separately, with the source and the time checked. Say plainly when the operator source could not be read, and check another operator or municipal source before answering from memory.

- Check fare and payment on the operator page for the same service, including flat fare versus distance fare, cash, card and IC card acceptance, and whether payment happens on boarding or alighting.

## Plan a route to a fixed departure

- Check the actual timetable or a route planner for the travel date, the day type and the target arrival time before the first answer when the user will act on a local train, bus or monorail route to reach a fixed departure such as a flight. Give the departure and arrival time of each leg from that check.

- Do not present rounded leg durations or an approximate leaving time as the plan, and label any time you could not check as an estimate beside the time itself. Name the source checked and the date it was checked for beside the route.

- Carry the origin, the destination, the date, the target arrival time and the walking pace into `browser.browse` when a route planner page needs interaction, and ask it to return each leg time, the transfer waits and the fare split.

- Work back from the check-in or security cutoff of the fixed departure, not from the departure time alone, and state the arrival time at the terminal that the plan targets. Add a larger buffer when the airport, station or transfer is unfamiliar to the user, and say how much buffer the plan holds before the cutoff.

- Show the next earlier departure as well when one missed connection would eat the buffer, so the user can choose earlier without asking again. Recheck the timetable for the earlier option instead of subtracting minutes from the first plan, because transfer waits change the arrival by more than the departure shift.

- Give a door-to-door leaving time that includes the walk to the first station, not only the first train departure. Offer the last departure that still meets the target arrival only as a comparison, and recommend the buffered one.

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
