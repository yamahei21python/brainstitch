---
name: business-trip-itinerary
description: Create or clean up Japanese domestic business-trip itineraries from flight, rail, bus, hotel, appointment, and reservation details, with prioritized checks, tight-connection warnings, fallback plans, and share-safe privacy guidance.
---

# Business Trip Itinerary

Use this skill when the user asks to organize, review, rewrite, or clean up a Japanese travel or business-trip schedule. Produce a finished itinerary that can be copied into a message or document.

## Core outcome

Turn the supplied facts into a chronological, easy-to-scan schedule. Preserve the user's times, names, fares, reservation details, and stated routes. Do not invent missing dates, connections, prices, or transport facts.

If the travel dates are missing, add placeholders such as `往路：＿＿月＿＿日（＿＿）` and `復路：＿＿月＿＿日（＿＿）` rather than guessing.

## Information priority

Put the most consequential items first:

1. Required documents and belongings.
2. Fixed flights, interviews, appointments, and check-in/check-out deadlines.
3. Very short transfers and the action needed to make them.
4. Delay alternatives and the condition that triggers them.
5. Optional route details such as preferred train cars, gates, exits, and walking routes.

Use a `## 最重要チェック` section before `## 往路` and `## 復路`. Typical items include:

- 搭乗情報・身分証
- 面接交通費の領収証
- 印鑑
- ICカードの事前チャージ
- 搭乗用QRコード・航空券情報
- 面接案内メール・担当者の連絡先
- A target arrival time before a fixed appointment, normally 10–15 minutes early when the user has supplied or requested such a buffer.

When train routes or buses are present, put the fare summary at the very bottom, after the complete `## 復路` section. Do not interrupt the chronological itinerary with a cost summary:

```markdown
## 交通費

- 電車代（往路）：○円
- 電車代（復路）：○円
- 電車代（往復合計）：○円
- バス代（往復）：○円
- 交通費合計：○円
```

## Schedule structure

Use this order unless the user requests another format:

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

...

## 交通費

...
```

Use `### 11:37　陶駅 出発` or `### 15:30頃　羽田空港から品川駅へ` for time entries. Keep one action or milestone per entry. Use `※` for risks, assumptions, or actions that must not be missed.

## Fares and cost summary

By default, keep fares out of the chronological movement entries and collect them in the final `## 交通費` section. Use the user's supplied amount when available. Label the basis when it matters, such as `IC運賃` or `きっぷ運賃`, and state whether the amount is one-way.

When useful, include a compact breakdown under the final summary:

```markdown
### 電車代の内訳

- 陶→綾川：200円
- 羽田空港→品川：330円（IC327円）
- 品川→大崎：160円（IC155円）
```

Only show per-segment fares inside the final cost section unless the user explicitly asks for fares beside each movement.

Avoid double-counting a through journey. If multiple train segments are covered by one fare, show the fare once for the paid journey and describe the transfer separately. If a route is split into separate paid journeys, show each fare and then sum them.

Assign each fare to the itinerary section where the movement actually occurs. A late-night return to the hotel after dinner still belongs to the same day's `往路` total; do not classify it as `復路` merely because it ends at the hotel. Before showing totals, list the actual railway segments included in `往路` and `復路` and check that no segment is omitted or counted twice.

At the bottom of the itinerary, show:

- 電車代（往路）
- 電車代（復路）
- 電車代（往復合計）
- バス代（往復）
- 交通費合計

Keep bus, flight, hotel, and restaurant costs separate from the train total. Put bus fares in the final `## 交通費` section, not in the chronological bus entries, unless the user explicitly requests otherwise. Never include bus fares in `電車代合計`.

If the fare is not supplied and the user expects an actual amount, verify the current fare using an up-to-date route or railway source. Consider IC versus paper-ticket fares and any transfer or special-fare conditions. If verification is not possible, write `運賃：要確認` instead of guessing, and do not include an unverified amount in the total.

## Put movement details inside the relevant schedule item

Do not create a detached `移動補足` section when the user wants a single integrated itinerary. Put these details directly under the relevant leg:

- 京急線の進行方向・号車
- 駅の改札、出口、連絡通路
- 大崎駅の南改札・新東口などの destination access
- 店舗へ向かう駅出口
- Hotel return route from the station

Keep the main schedule readable by attaching each detail to the correct departure or arrival entry, rather than collecting all station instructions at the end.

## Risk handling

Call out a connection when it is especially tight:

- Train-to-bus connections of around 5 minutes or less: state the exact transfer time and advise preparing the IC card or ticket in advance.
- Airport-to-bus connections of around 15 minutes: label them as a priority, advise going directly to the bus stop, and preserve any user-provided later departure as the fallback.
- If checked baggage may make a connection tighter, say so conditionally; do not assume whether baggage exists unless provided.
- If an appointment ends close to a restaurant reservation, state the likely lateness risk and advise contacting the restaurant if the appointment runs long.
- If a schedule depends on a specific travel date, require the date and verify the date-specific flight and bus timetable before presenting it as confirmed. If the date is missing, mark the times as date-dependent and leave a clear confirmation item.
- If the destination is a multi-floor office, distinguish the building arrival, general reception floor, and actual meeting floor. If those differ, show the reception route explicitly and flag any conflict with the invitation.

Make alternatives explicit, for example:

```markdown
### 飛行機が遅れた場合

14:35発に間に合わない場合は、16:45発へ変更する。
- 16:45　高松空港 発
- 17:05　綾川駅 着
```

Do not hide a fallback in a general notes section.

## Privacy and sharing

If the itinerary may be shared, add a short note recommending removal of reservation numbers, restaurant phone numbers, and unnecessary detailed addresses. Keep those values in the personal version when they are useful for the traveler. Do not remove them automatically if the user requested a private working copy.

## Review before delivering

Check that:

- The chronology is internally consistent.
- Every fixed appointment has a place, time, and arrival target where relevant.
- A multi-floor office visit identifies the general reception floor separately from the meeting floor.
- Required items are visible near the top and repeated at the appointment if useful.
- Boarding QR information and the interview contact are included in the checklist when relevant.
- A single `## 交通費` section appears at the very bottom and does not interrupt the itinerary.
- The fare summary does not mix train and bus costs.
- Each railway segment is assigned to the correct itinerary section based on when it occurs.
- The outbound, return, and round-trip train totals are arithmetically consistent.
- Each tight transfer has a clear action and fallback.
- Vehicle positions and station exits appear under the corresponding itinerary item.
- Date-dependent flight and bus times are either verified for the stated date or clearly marked for confirmation.
- No missing date or uncertain fact has been silently filled in.
- Reservation details are clearly marked as personal or share-sensitive when appropriate.

If the user asks for factual verification of current flight terminals, timetables, fares, or routes, verify those separately rather than presenting the supplied plan as confirmed. Otherwise, treat the user's supplied itinerary as the source of truth and focus on clarity and structure.
