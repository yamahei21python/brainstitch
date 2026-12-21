# Business Trip Itinerary

## Build the itinerary

- Use this skill when the user asks to organize, review, rewrite or clean up a Japanese domestic business trip or travel schedule.

- Produce a finished itinerary that the user can copy into a message or a document.

- Turn the supplied facts into a chronological schedule that is easy to scan.

- Preserve the times, names, fares, reservation details and routes that the user supplied.

- Do not invent missing dates, connections, prices or transport facts.

- Add placeholders such as `往路：＿＿月＿＿日（＿＿）` and `復路：＿＿月＿＿日（＿＿）` when the travel dates are missing instead of guessing.

- Treat the itinerary the user supplied as the source of truth and focus on clarity and structure unless the user asks for factual verification.

- Read [the original Codex version](references/codex-original.md) when a rule in this skill is ambiguous or the user asks what the original said.

## Put the most important checks first

- Order the content by consequence, starting with required documents and belongings.

- Place fixed flights, interviews, appointments and check-in or check-out deadlines after the required items.

- Place very short transfers and the action needed to make them after the fixed commitments.

- Place delay alternatives and the condition that triggers them after the tight transfers.

- Place optional route details such as preferred train cars, gates, exits and walking routes last.

- Start the itinerary with a `## 最重要チェック` section before the `## 往路` and `## 復路` sections.

- Include boarding information and identification, receipts for interview travel expenses, a seal, a charged IC card, boarding QR codes, ticket information, the appointment email and the contact for the person in charge when they apply.

- Set a target arrival time 10 to 15 minutes before a fixed appointment when the user has supplied or requested such a buffer.

## Structure the schedule

- Use the structure below unless the user requests another format.

```markdown
# 東京出張スケジュール

- 往路：日付
- 復路：日付

## 最重要チェック

## 往路

### 時刻　出発地 → 到着地

- 交通手段・便名
- 所要時間・運賃・予約条件
- 乗り換え、改札、出口、車両位置など、その区間で必要な補足

## 復路

## 交通費
```

- Write time entries such as `### 11:37　陶駅 出発` or `### 15:30頃　羽田空港から品川駅へ`.

- Keep one action or one milestone in each entry.

- Mark risks, assumptions and actions that must not be missed with `※`.

## Keep fares in the final cost section

- Keep fares out of the chronological movement entries by default and collect them in a single `## 交通費` section at the very bottom, after the complete `## 復路` section.

- Never interrupt the chronological itinerary with a cost summary.

- Use the amount the user supplied when one is available.

- Label the basis when it matters, such as `IC運賃` or `きっぷ運賃`, and state whether the amount is one way.

- Show per segment fares only inside the final cost section unless the user explicitly asks for fares beside each movement.

- Include a compact breakdown under the final summary when it helps, listing each paid segment and its fare.

```markdown
### 電車代の内訳

- 陶→綾川：200円
- 羽田空港→品川：330円（IC327円）
- 品川→大崎：160円（IC155円）
```

- Show the fare once for a paid through journey and describe the transfer separately, so a through fare is never counted twice.

- Show each fare separately and then sum them when a route is split into separate paid journeys.

- Assign each fare to the itinerary section where the movement actually occurs.

- Count a late night return to the hotel after dinner in the outbound total for that same day, and do not classify it as part of the return journey only because it ends at the hotel.

- List the actual railway segments included in the outbound and return totals before showing the totals, and check that no segment is omitted or counted twice.

- Show the outbound train fare, the return train fare, the round trip train total, the round trip bus fare and the total transport cost at the bottom.

```markdown
## 交通費

- 電車代（往路）：○円
- 電車代（復路）：○円
- 電車代（往復合計）：○円
- バス代（往復）：○円
- 交通費合計：○円
```

- Keep bus, flight, hotel and restaurant costs separate from the train total.

- Put bus fares in the final `## 交通費` section instead of the chronological bus entries unless the user explicitly requests otherwise.

- Never include bus fares in the train fare total.

- Verify the current fare from an up to date route or railway source when no fare is supplied and the user expects an actual amount.

- Consider IC fares against paper ticket fares and any transfer or special fare conditions during verification.

- Write `運賃：要確認` instead of guessing when verification is not possible, and leave unverified amounts out of the total.

## Put movement details with the leg they belong to

- Put movement details directly under the relevant leg instead of creating a detached `移動補足` section when the user wants a single integrated itinerary.

- Attach the direction of travel and the car number for Keikyu Line trains, station gates, exits and connecting passages, destination access such as the south gate or the new east exit at Osaki Station, the station exit for a shop and the route back to the hotel from the station to the entry they belong to.

- Keep the main schedule readable by attaching each detail to the correct departure or arrival entry instead of collecting every station instruction at the end.

## Handle tight connections and other risks

- State the exact transfer time and advise the user to prepare the IC card or ticket in advance for a train to bus connection of around 5 minutes or less.

- Label an airport to bus connection of around 15 minutes as a priority, advise going directly to the bus stop, and preserve any later departure the user provided as the fallback.

- State conditionally that checked baggage may make a connection tighter, and do not assume whether baggage exists unless the user provided it.

- State the likely lateness risk when an appointment ends close to a restaurant reservation, and advise contacting the restaurant if the appointment runs long.

- Require the travel date and verify the date specific flight and bus timetables before presenting the schedule as confirmed when the schedule depends on a specific date.

- Mark the times as date dependent and leave a clear confirmation item when the date is missing.

- Distinguish the building arrival, the general reception floor and the actual meeting floor for a destination in a multi floor office.

- Show the reception route explicitly and flag any conflict with the invitation when those floors differ.

- Make alternatives explicit in their own subsection, such as `### 飛行機が遅れた場合`, with the trigger condition and the replacement times.

```markdown
### 飛行機が遅れた場合

14:35発に間に合わない場合は、16:45発へ変更する。
- 16:45　高松空港 発
- 17:05　綾川駅 着
```

- Do not hide a fallback in a general notes section.

## Protect private details when sharing

- Add a short note recommending the removal of reservation numbers, restaurant phone numbers and unnecessary detailed addresses when the itinerary may be shared.

- Keep those values in the personal version when they are useful for the traveler.

- Do not remove them automatically when the user requested a private working copy.

- Mark reservation details as personal or share sensitive when appropriate.

## Review before delivering

- Check that the chronology is internally consistent.

- Check that every fixed appointment has a place, a time and an arrival target where relevant.

- Check that a multi floor office visit identifies the general reception floor separately from the meeting floor.

- Check that required items are visible near the top and repeated at the appointment when useful.

- Check that boarding QR information and the appointment contact are included in the checklist when relevant.

- Check that a single `## 交通費` section appears at the very bottom and does not interrupt the itinerary.

- Check that the fare summary does not mix train and bus costs.

- Check that each railway segment is assigned to the correct itinerary section based on when it occurs.

- Check that the outbound, return and round trip train totals are arithmetically consistent.

- Check that each tight transfer has a clear action and a fallback.

- Check that vehicle positions and station exits appear under the corresponding itinerary item.

- Check that date dependent flight and bus times are either verified for the stated date or clearly marked for confirmation.

- Check that no missing date or uncertain fact has been silently filled in.

- Verify current flight terminals, timetables, fares and routes separately when the user asks for factual verification, instead of presenting the supplied plan as confirmed.

## Available connectors

- [Places Search](/opt/hatch/connectors/places/CONNECTOR.md) for station area venues, restaurants and destination details on the itinerary.

- [Google Calendar](/opt/hatch/connectors/google_calendar/CONNECTOR.md) for fixed appointments and deadlines that anchor the itinerary.

- [Gmail](/opt/hatch/connectors/gmail/CONNECTOR.md) for reservation confirmations and appointment notices the user has received.

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.
