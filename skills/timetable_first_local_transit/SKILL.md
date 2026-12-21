# Timetable First Local Transit

## Check the timetable before the first answer

- Apply this correction when the user will act on a local train, bus or monorail route to reach a fixed departure such as a flight, and the base skill would otherwise answer from navigation estimates or memory.

- Check the actual timetable or a route planner for the travel date, the day type and the target arrival time before the first answer, and give the departure and arrival time of each leg from that check.

- Do not present rounded leg durations or an approximate leaving time as the plan, and label any time you could not check as an estimate beside the time itself.

- Carry the origin, the destination, the date, the target arrival time and the walking pace into `browser.browse` when a route planner page needs interaction, and ask it to return each leg time, the transfer waits and the fare split.

- Name the source you checked and the date it was checked for beside the route so the user can see the times are timetable times and not estimates.

## Build the buffer into the first plan

- Work back from the check-in or security cutoff of the fixed departure, not from the departure time alone, and state the arrival time at the terminal that the plan targets.

- Add a larger buffer when the airport, station or transfer is unfamiliar to the user, and say how much buffer the plan holds before the cutoff.

- Show the next earlier departure as well when one missed connection would eat the buffer, so the user can choose earlier without asking again.

- Recheck the timetable for the earlier option instead of subtracting minutes from the first plan, because transfer waits change the arrival by more than the departure shift.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Give a door-to-door leaving time that includes the walk to the first station, not only the first train departure.

- Offer the last departure that still meets the target arrival only as a comparison, and recommend the buffered one.
