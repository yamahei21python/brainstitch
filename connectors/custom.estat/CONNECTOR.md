# Estat

- `custom.estat` connects Muse to the e-Stat API (政府統計の総合窓口） through its REST API. It authenticates with the registered `api_key` credential, which e-Stat reads as the `appId` query parameter, and calls only `api.e-stat.go.jp`.

- Helpers live in `~/workspace/custom-connectors/custom.estat/bin/`. `estat_api.py` calls one API operation per invocation and prints the JSON response.

- The user issues the application ID on e-Stat itself. The path is login, then マイページ, then API機能（アプリケーションID発行）, then 発行 after filling the name, URL and overview fields. Up to 3 IDs per account.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "estat",
  "auth_scheme": "api_key",
  "placement": "query_param:appId",
  "api_hosts": ["api.e-stat.go.jp"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.estat/bin/estat_api.py call getStatsList statsCode=00200573 limit=3
```

- A healthy response has STATUS 0 in the RESULT object of the returned body.

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Call the API

- Run one operation per call. Supported operation names are getStatsList, getMetaInfo, getStatsData and getDataCatalog. Pass parameters as key=value pairs. This is a read only connector.

```text
python3 ~/workspace/custom-connectors/custom.estat/bin/estat_api.py call getStatsData statsDataId=<id> cdArea=00000 cdCat01=0001,0161,0178 cdTab=1,3 cdTime=<id>
```

- The base URL is `https://api.e-stat.go.jp/rest/3.0/app/json/`. The helper adds the appId surrogate itself, so never put an appId parameter in the arguments.

- e-Stat returns HTTP 200 even for errors. Read the RESULT.STATUS field in the body instead. STATUS 0 means success, STATUS 1 means the query matched no data, and STATUS 100 means authentication failed.

- Discovery order that works: find tables with getStatsList and a statsCode or searchWord, read dimensions with getMetaInfo, then fetch values with getStatsData using the category codes from the meta response.

- Time codes in the monthly tables are 10 digits. The year is the first 4 characters and the month is characters 7 and 8. Meta time lists are not reliably sorted, so sort by year and month yourself.

- The newest month in a meta time list can exist before its data is published. When getStatsData returns STATUS 1 for the newest month, step back one month and retry.

## Verified tables

- Consumer price index: statsDataId <id> （消費者物価指数 2025年基準）. Use area 00000 （全国）, tab 1 for the index and tab 3 for the year on year percent change. Item codes are 0001 for 総合， 0161 for 生鮮食品を除く総合 and 0178 for 生鮮食品及びエネルギーを除く総合. Verified value: September 2026 all items 102.2, up 2.1 percent year on year.

- Household survey: statsDataId <id> （家計調査 家計収支編 二人以上の世帯， 用途分類（総数）). Use cat01 059 （消費支出）, cat02 03 （二人以上の世帯）, area 00000 and tab 01 （金額）. Verified value: September 2026 consumption expenditure 289,536 yen per household. This table carries amounts only, so a year on year rate computed from it is nominal, not the real rate from the press release.

- Trade statistics on e-Stat are detailed annual breakdowns by commodity and country. The monthly headline trade balance is not published there as a time series table, verified through getStatsList on 2026-11-14.

## Use from the ajipondu collector

- The collector at `~/workspace/ajipondu-x-collection/collector/collect.py` imports `estat_api.py` as a module in its do_estat step and tracks the two verified tables above.

- The unattended hook run also works. A detached run launched by the ajipondu-collect hook checker on 2026-11-14 finished with both e-Stat datasets unchanged and no failures, so the surrogate swap works outside an agent turn.

## Recover from errors

- STATUS 100 means the appId was missing or wrong. Confirm the helper built the URL with the surrogate and that the request went to api.e-stat.go.jp before reconnecting.

- STATUS 1 means no data matched. Loosen one filter at a time, starting with the time code, and check the codes against getMetaInfo output.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- This connector is read only. It cannot register an account or issue an application ID, because the user does both on the e-Stat site.

- e-Stat asks API users to avoid high frequency access. The collector calls it a few times per run, a few runs per day.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
