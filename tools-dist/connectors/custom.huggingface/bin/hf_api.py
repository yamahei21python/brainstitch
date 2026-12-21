#!/usr/bin/env python3
"""Hugging Face (custom.huggingface) helper: whoami verification.

The access token never appears here. dynamic_credentials places an hsurr:
surrogate in the Authorization Bearer header, and the runtime swaps in the
real credential only on the approved request to huggingface.co.

Usage:
  python3 hf_api.py whoami
"""
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://huggingface.co"
HOST = "huggingface.co"
CONNECTOR = "custom.huggingface"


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


def whoami():
    result = call("/api/whoami-v2")
    resp = result.get("response") or {}
    auth = resp.get("auth") or {}
    access_token = auth.get("accessToken") or {}
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "name": resp.get("name"),
        "fullname": resp.get("fullname"),
        "email": resp.get("email"),
        "email_verified": (resp.get("emailVerified")),
        "token_name": access_token.get("displayName"),
        "token_role": access_token.get("role"),
        "error": result.get("error"),
    }
    if result.get("http") != 200:
        summary["response"] = resp
    return summary


def main():
    if len(sys.argv) != 2 or sys.argv[1] != "whoami":
        print(json.dumps({"error": "usage: hf_api.py whoami"}))
        sys.exit(2)
    print(json.dumps(whoami(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
