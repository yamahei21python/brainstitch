# Infura

- `custom.infura` connects Muse to Infura's JSON-RPC APIs through its registered API key. Auth is the URL path method from Infura's official endpoint list: requests go to `https://<network>.infura.io/v3/<KEY>`; the runtime swaps the real key in only on approved requests to the registered hosts. Muse never sees the key value. The optional "API key secret" (basic auth) is NOT used and must stay disabled on the key.
- Registered hosts: `base-mainnet.infura.io`, `mainnet.infura.io`, `arbitrum-mainnet.infura.io`.
- Helper: `~/workspace/custom-connectors/custom.infura/bin/infura_rpc.py`
  - `python3 infura_rpc.py check` — Base sanity check: eth_chainId (expect 0x2105 = 8453) + eth_blockNumber.
  - `python3 infura_rpc.py call <base|eth|arb> <method> [params-json]` — generic JSON-RPC call.
  - Never print a built request URL: it carries the credential surrogate.
- Status: VERIFIED WORKING 2026-11-02 20:37 JST — connector check passed (Base chainId 0x2105/8453 + live block, HTTP 200) and eth/arb calls returned 200. Account created 2026-11-02 by the owner in the Muse browser (dedicated account); API key registered through the Vault API connection (url_path_segment /v3/{}).
- GOTCHA (diagnosed 2026-11-02): the surrogate must be substituted into the URL path RAW. `url_with_surrogate_path_segment` percent-encodes it (hsurr%3A...), the runtime then does not recognise/swap it, and Infura answers 401 'invalid project id' even with the correct key stored — three pastes failed this way before the mechanism was isolated (encoded 401 vs raw 200, same stored value). The helper therefore uses dynamic_credential_entry + raw substitution. The first paste had ALSO stored a wrong value (the longer API-key-secret-like string; the valid key is the 32-char hex project ID, owner-verified via screenshot + transient curl test on all three networks).
- The first surrogate call may time out while its approval is pending; retry once before judging.
