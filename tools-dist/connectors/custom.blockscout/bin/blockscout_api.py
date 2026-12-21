#!/usr/bin/env python3
"""Call the Blockscout (Base) API with the custom.blockscout connector credential.

Auth: the API key is sent as the query parameter `apikey` (registered
placement). This process only ever handles a surrogate from Muse's
credential store; the exit layer substitutes the real key.

Usage:
  blockscout_api.py stats
  blockscout_api.py block <block_number>
  blockscout_api.py address <0x...>
  blockscout_api.py tx <0x...>
  blockscout_api.py get /api/v2/<path> key=value ...
"""
import json
import sys
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
import dynamic_credentials as dc  # noqa: E402

BASE = "https://base.blockscout.com"


def call(path, params=None):
    url = BASE + path
    if params:
        url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
    url = dc.url_with_surrogate_query_param(url, "custom.blockscout", allowed_hosts=["base.blockscout.com"])
    # NOTE: urllib through this environment's proxy truncates/disconnects on
    # this host; curl is the reliable transport here (same lesson as the shelf).
    import subprocess
    for attempt in range(3):
        p = subprocess.run(
            ["curl", "-sS", "-m", "30", "-A",
             "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
             "-H", "Accept: application/json",
             "-w", "\n%{http_code}", url],
            capture_output=True, text=True, timeout=40)
        out = p.stdout
        if p.returncode == 0 and "\n" in out:
            raw, _, code = out.rpartition("\n")
            try:
                return int(code), json.loads(raw)
            except Exception:
                return int(code), raw[:500]
        last = (p.returncode, p.stderr[:200])
    return 0, f"curl failed after retries: {last}"


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == "stats":
        status, body = call("/api/v2/stats")
    elif cmd == "block" and len(rest) == 1:
        status, body = call(f"/api/v2/blocks/{rest[0]}")
    elif cmd == "address" and len(rest) == 1:
        status, body = call(f"/api/v2/addresses/{rest[0]}")
    elif cmd == "tx" and len(rest) == 1:
        status, body = call(f"/api/v2/transactions/{rest[0]}")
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
