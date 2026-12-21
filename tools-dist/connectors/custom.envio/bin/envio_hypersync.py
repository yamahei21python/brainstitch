#!/usr/bin/env python3
"""Envio HyperSync (custom.envio) helper.

The token never appears here: dynamic_credentials places an hsurr: surrogate
in the Authorization: Bearer header and the runtime swaps in the real token
only on the approved request to base.hypersync.xyz.

Usage:
  python3 envio_hypersync.py height
  python3 envio_hypersync.py query <query.json>
"""
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

CONNECTOR = "custom.envio"
HOST = "base.hypersync.xyz"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused")


def call(method, path, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    request = urllib.request.Request(f"https://{HOST}{path}", data=data,
                                     method=method, headers=headers)
    add_surrogate_to_request(request, CONNECTOR, allowed_hosts=[HOST])
    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return {"http": response.status, "elapsed_s": round(time.time() - started, 2),
                    "response": read_json_response(response)}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = raw[:300]
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2), "response": payload}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time() - started, 2), "error": str(e)}


def main(argv):
    if len(argv) >= 2 and argv[1] == "height":
        print(json.dumps(call("GET", "/height"), ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 3 and argv[1] == "query":
        with open(argv[2]) as f:
            query = json.load(f)
        print(json.dumps(call("POST", "/query", query), ensure_ascii=False, indent=2))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
