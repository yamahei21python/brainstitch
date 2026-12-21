#!/usr/bin/env python3
"""Tailscale Admin API helper. Usage: tailscale_api.py <METHOD> <path> [json-file]
Path example: /api/v2/tailnet/-/acl
"""
import json, sys, urllib.request, urllib.error
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")

def main():
    method, path = sys.argv[1], sys.argv[2]
    data = None
    headers = {"Accept": "application/json"}
    if len(sys.argv) > 3:
        with open(sys.argv[3], "rb") as f:
            data = f.read()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request("https://api.tailscale.com" + path, data=data, method=method, headers=headers)
    add_surrogate_to_request(req, "custom.tailscale-admin", allowed_hosts=["api.tailscale.com"])
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as resp:
            body = resp.read().decode()
            print(resp.status)
            print(body)
    except urllib.error.HTTPError as e:
        print(e.code)
        print(e.read().decode(errors="replace"))

if __name__ == "__main__":
    main()
