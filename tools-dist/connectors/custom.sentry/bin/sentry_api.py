#!/usr/bin/env python3
"""Call the Sentry API with the custom.sentry connector credential.

Auth: the personal auth token is sent as an `Authorization: Bearer`
header (registered placement). This process only ever handles a
surrogate from Muse's credential store; the exit layer substitutes
the real token. The token carries read-only scopes (org:read,
project:read, event:read, member:read).

Usage:
  sentry_api.py orgs                    # list organizations
  sentry_api.py projects <org>          # list projects in an organization
  sentry_api.py get /api/0/<path> key=value ...
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

BASE = "https://sentry.io"


def call(path, params=None):
    entry = dc.dynamic_credential_entry("custom.sentry", "access_token")
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {entry['surrogate']}",
                 "Accept": "application/json"},
    )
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
    if not args:
        print(__doc__)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == "orgs":
        status, body = call("/api/0/organizations/")
    elif cmd == "projects" and rest:
        status, body = call(f"/api/0/organizations/{rest[0]}/projects/")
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
