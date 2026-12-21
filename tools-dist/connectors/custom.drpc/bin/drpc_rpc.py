#!/usr/bin/env python3
"""Call dRPC JSON-RPC endpoints with the custom.drpc connector credential.

Auth: the API key sits in the URL path (registered placement
url_path_segment `/base/{}`). This process only ever handles a surrogate
from Muse's credential store; the exit layer substitutes the real key.
The same key works for other networks under /<network>/<key>; only Base
is the registered placement, other networks are untested passthroughs.

Usage:
  drpc_rpc.py call <method> [params-json]        # Base
  drpc_rpc.py call-net <network> <method> [params-json]
"""
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

HOST = "https://lb.drpc.live"


def build_url(network):
    entry = dc.dynamic_credential_entry("custom.drpc", "access_token")
    return f"{HOST}/{network}/{entry['surrogate']}"


def rpc(network, method, params):
    url = build_url(network)
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                          "params": params}).encode()
    req = urllib.request.Request(url, data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        try:
            raw = e.read()
        except Exception:
            raw = b""
        return e.code, raw.decode(errors="replace")[:500]


def main():
    args = sys.argv[1:]
    if len(args) < 2 or args[0] not in ("call", "call-net"):
        print(__doc__)
        return 2
    if args[0] == "call":
        network, method, rest = "base", args[1], args[2:]
    else:
        network, method, rest = args[1], args[2], args[3:]
    params = json.loads(rest[0]) if rest else []
    status, body = rpc(network, method, params)
    print(json.dumps({"status": status, "body": body}, ensure_ascii=False, indent=1)[:2000])
    ok = status == 200 and isinstance(body, dict) and "result" in body
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
