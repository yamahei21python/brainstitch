# Chainstack (custom.chainstack)

Use Chainstack through its registered API.

Status: VERIFIED WORKING (2026-11-03) — account and Base node created by the owner under the
dedicated account (Developer plan). The node key was stored via the Vault capture link issued in
the MAIN chat (API-key capture links from the originating side chat return "invalid"). Verified
end-to-end the same day via the helper: `eth_chainId` → 0x2105 (8453) and `eth_blockNumber` → 200.

## Auth

- Node key via Muse's registered API connection for `custom.chainstack`.
- Placement: URL path segment — `https://base-mainnet.core.chainstack.com/<KEY>`; the same key
  works for the WSS endpoint `wss://base-mainnet.core.chainstack.com/<KEY>`.
- Never ask the user for the key and never print or echo it. Helpers receive only a surrogate;
  the real key is substituted outside this VM.
- The console (console.chainstack.com) cannot be operated from the Muse browser: its sign-in
  is gated by a Cloudflare bot check that rejects the agent browser (verified 2026-11-03, six
  attempts). Console operations belong to the owner; API/RPC use belongs to Muse. The console
  login itself is saved in the Secure Vault and the credentials appear valid (no password error;
  the session showed the account correctly).
- Separately, the owner created a Multichain API project whose `mt_...` auth token is NOT a
  platform/management API key (Bearer and X-API-Key against api.chainstack.com both return
  "credentials were not provided"). Its use is tied to Multichain API endpoints; not yet stored.

## Helper

`bin/chainstack_rpc.py`

- `chainstack_rpc.py chain_id` — expect 0x2105.
- `chainstack_rpc.py block_number` — current Base height.
- `chainstack_rpc.py call <method> [params-json]` — arbitrary JSON-RPC.

## Use in the Aizawa / DeFi work

- Third independent Base RPC alongside Alchemy and Infura (REF-01 RPCRouter material, and a
  fallback when either lane rate-limits). The WSS form also covers the long-standing
  DEFI-157 need for a live WebSocket RPC endpoint.
