#!/usr/bin/env python3
"""Call the Chainbase Web3 API with the custom.chainbase connector credential.

Auth: the project API key is sent as the custom header `x-api-key`
(registered placement). This process only ever handles a surrogate from
Muse's credential store; the exit layer substitutes the real key.

Transport: curl with a browser User-Agent. Verified 2026-11-03: Python
urllib's default signature is rejected by Cloudflare on this host
(Error 1010, browser_signature_banned); curl with a browser UA passes.

Usage:
  chainbase_api.py balance <chain_id> <address>   # native token balance
  chainbase_api.py tokens  <chain_id> <address>   # ERC20 tokens owned
  chainbase_api.py get /v1/<path> key=value ...
"""
import json
import subprocess
import sys
import urllib.parse

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

BASE = "https://api.chainbase.online"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")


def call(path, params=None):
    entry = dc.dynamic_credential_entry("custom.chainbase", "access_token")
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    out = subprocess.run(
        ["curl", "-sS", "-m", "30", "-w", "\n%{http_code}", "-A", UA,
         "-H", f"x-api-key: {entry['surrogate']}",
         "-H", "Accept: application/json", url],
        capture_output=True, text=True)
    body, _, code = out.stdout.rpartition("\n")
    try:
        parsed = json.loads(body)
    except Exception:
        parsed = body[:500]
    return int(code), parsed


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == "balance" and len(rest) == 2:
        status, body = call("/v1/account/balance", {"chain_id": rest[0], "address": rest[1]})
    elif cmd == "tokens" and len(rest) == 2:
        status, body = call("/v1/account/tokens", {"chain_id": rest[0], "address": rest[1]})
    elif cmd == "get" and rest:
        params = dict(kv.split("=", 1) for kv in rest[1:] if "=" in kv)
        status, body = call(rest[0], params or None)
    else:
        print(__doc__)
        return 2
    print(json.dumps({"status": status, "body": body}, ensure_ascii=False, indent=1)[:3000])
    return 0 if status == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
