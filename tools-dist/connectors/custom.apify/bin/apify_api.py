#!/usr/bin/env python3
"""Apify (custom.apify) helper: account verification and light reads.

The Personal API token never appears here. dynamic_credentials places an
hsurr: surrogate in the Authorization Bearer header, and the runtime swaps
in the real credential only on the approved request to api.apify.com.

Usage:
  python3 apify_api.py me        # GET /v2/users/me (whoami-style check)
  python3 apify_api.py actors    # GET /v2/actors?limit=5 (light list read)
"""
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.apify.com"
HOST = "api.apify.com"
CONNECTOR = "custom.apify"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(path, timeout=30):
    request = urllib.request.Request(BASE + path, method="GET")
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
            payload = {"raw": raw}
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2), "response": payload}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time() - started, 2), "error": str(e)}


def me():
    result = call("/v2/users/me")
    resp = result.get("response") or {}
    data = resp.get("data") or {}
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "id": data.get("id"),
        "username": data.get("username"),
        "email": data.get("email"),
        "plan_id": (data.get("plan") or {}).get("id") if isinstance(data.get("plan"), dict) else None,
        "error": result.get("error"),
    }
    if result.get("http") != 200:
        summary["response"] = resp
    return summary


def actors():
    result = call("/v2/actors?limit=5&offset=0")
    resp = result.get("response") or {}
    data = resp.get("data") or {}
    items = data.get("items") or []
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "total": data.get("total"),
        "count_returned": len(items),
        "names": [it.get("name") for it in items if isinstance(it, dict)],
        "error": result.get("error"),
    }
    if result.get("http") != 200:
        summary["response"] = resp
    return summary


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("me", "actors"):
        print(json.dumps({"error": "usage: apify_api.py me|actors"}))
        sys.exit(2)
    print(json.dumps(me() if sys.argv[1] == "me" else actors(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
