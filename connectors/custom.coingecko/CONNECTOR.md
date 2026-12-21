# CoinGecko (custom.coingecko)

Use CoinGecko through its registered API.

Status: VERIFIED WORKING (2026-11-02) — account registered by the owner under the dedicated account;
the Demo (free) API key was stored via the Vault capture link issued in the MAIN chat (the capture
session in the originating side chat returned "invalid" on every attempt — same session id reused;
issuing from a different chat worked). Verified end-to-end the same day via the helper:
`GET /api/v3/ping` → 200 and `GET /api/v3/simple/price` → 200 (ETH/USD live).

## Auth

- API key via Muse's registered API connection for `custom.coingecko`.
- Placement: custom header `x-cg-demo-api-key` on host `api.coingecko.com` (Demo plan).
- Never ask the user for the key and never print or echo it. Helpers receive only a surrogate;
  the real key is substituted outside this VM. Do not paste the key into files, tickets, prompts,
  or external services.

## Helper

`bin/coingecko_api.py`

- `coingecko_api.py ping` — connectivity check.
- `coingecko_api.py price <ids-csv> <vs>` — simple prices, e.g. `price ethereum,usd-coin usd`.
- `coingecko_api.py get <path> [k=v ...]` — arbitrary GET on api.coingecko.com.

## Use in the Aizawa / DeFi work

- Token metadata incl. contract decimals (replaces the 18-decimal assumption, BUG-08) and
  ETH/token USD prices (replaces the hardcoded $3,000 ETH price, REF-06). Demo plan limits are
  modest — batch and cache; do not call per-transaction in a hot loop.
