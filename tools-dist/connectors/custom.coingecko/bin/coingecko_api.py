#!/usr/bin/env python3
"""Call the CoinGecko API with the custom.coingecko connector credential.

Auth: the Demo API key is sent as the custom header `x-cg-demo-api-key`
(registered placement). This process only ever handles a surrogate from
Muse's credential store; the exit layer substitutes the real key.

Usage:
  coingecko_api.py ping
  coingecko_api.py price ethereum,usd-coin usd
  coingecko_api.py get /api/v3/coins/ethereum key=value ...
"""
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

BASE = "https://api.coingecko.com"


def call(path, params=None):
    entry = dc.dynamic_credential_entry("custom.coingecko", "access_token")
    url = BASE + path
    if params:
        url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(
        url,
        headers={"x-cg-demo-api-key": entry["surrogate"], "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    if cmd == "ping":
        status, body = call("/api/v3/ping")
    elif cmd == "price" and len(sys.argv) == 4:
        status, body = call(
            "/api/v3/simple/price", {"ids": sys.argv[2], "vs_currencies": sys.argv[3]}
        )
    elif cmd == "get" and len(sys.argv) >= 3:
        params = dict(p.split("=", 1) for p in sys.argv[3:] if "=" in p)
        status, body = call(sys.argv[2], params or None)
    else:
        print(__doc__)
        return 2
    print("HTTP", status)
    print(json.dumps(body, indent=2) if not isinstance(body, str) else body)
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
