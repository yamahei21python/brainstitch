#!/usr/bin/env python3
"""Call the Chainstack Base node with the custom.chainstack connector credential.

Auth: the node key is the URL path segment of
https://base-mainnet.core.chainstack.com/<KEY> (registered placement
url_path_segment). This process only ever handles a surrogate; raw
substitution of the {surrogate} placeholder happens below and the real key
is substituted by the exit layer.

Usage:
  chainstack_rpc.py chain_id
  chainstack_rpc.py block_number
  chainstack_rpc.py call <method> [params-json]
"""
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

HOST = "base-mainnet.core.chainstack.com"


def rpc(method, params):
    entry = dc.dynamic_credential_entry("custom.chainstack", "access_token")
    url = "https://" + HOST + "/" + entry["surrogate"]
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    ).encode()
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:500]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    cmd = sys.argv[1]
    if cmd == "chain_id":
        status, body = rpc("eth_chainId", [])
    elif cmd == "block_number":
        status, body = rpc("eth_blockNumber", [])
    elif cmd == "call" and len(sys.argv) >= 3:
        params = json.loads(sys.argv[3]) if len(sys.argv) > 3 else []
        status, body = rpc(sys.argv[2], params)
    else:
        print(__doc__)
        return 2
    print("HTTP", status)
    print(json.dumps(body, indent=2) if not isinstance(body, str) else body)
    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
