#!/usr/bin/env python3
"""Cloudflare API helper for the custom.cloudflare connector.

The API token (estama-r2-admin: Workers Scripts Edit, Workers R2
Storage Edit, Account Settings Read) is never read directly: requests
carry a surrogate that the runtime swaps for the stored token on
egress to api.cloudflare.com.

Usage:
  cloudflare_api.py api METHOD /path [--body JSON]

Paths are account-scoped by the caller, e.g.
  /accounts/<account_id>/r2/buckets
"""
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

CONNECTOR = "custom.cloudflare"
HOSTS = ["api.cloudflare.com"]
BASE = "https://api.cloudflare.com/client/v4"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, body=None, raw_body=None, content_type=None):
    data = raw_body
    if body is not None:
        data = json.dumps(body).encode()
        content_type = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if content_type:
        req.add_header("Content-Type", content_type)
    add_surrogate_to_request(req, CONNECTOR, allowed_hosts=HOSTS)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
            return resp.status, read_json_response(resp)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:500].decode("utf-8", "replace")}
        return e.code, payload


def main(argv):
    if len(argv) < 4 or argv[1] != "api":
        print(__doc__)
        return 2
    method, path = argv[2], argv[3]
    body = None
    if "--body" in argv:
        body = json.loads(argv[argv.index("--body") + 1])
    status, payload = call(method, path, body=body)
    print(json.dumps({"status": status, **(payload if isinstance(payload, dict) else {"result": payload})},
                     ensure_ascii=False, indent=1))
    return 0 if status < 400 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
