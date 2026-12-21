#!/usr/bin/env python3
"""Call the Healthchecks.io API with the custom.healthchecks connector credential.

Auth: the API key is sent as the custom header `X-Api-Key` (registered
placement). This process only ever handles a surrogate from Muse's
credential store; the exit layer substitutes the real key.

Usage:
  healthchecks_api.py checks            # list checks in all projects
  healthchecks_api.py channels          # list notification channels
  healthchecks_api.py get /api/v3/<path> key=value ...
"""
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

BASE = "https://healthchecks.io"


def call(path, params=None):
    entry = dc.dynamic_credential_entry("custom.healthchecks", "access_token")
    url = BASE + path
    if params:
        url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(
        url,
        headers={"X-Api-Key": entry["surrogate"], "Accept": "application/json"},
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
    if cmd == "checks":
        status, body = call("/api/v3/checks/")
    elif cmd == "channels":
        status, body = call("/api/v3/channels/")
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
