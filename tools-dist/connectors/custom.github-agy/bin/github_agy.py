#!/usr/bin/env python3
"""custom.github-agy helper: hand the repo-scoped GitHub PAT to Google's
managed-agent Credentials API so Antigravity can clone the private repo
example-user21python/defi-wallet-analyzer, without the token ever appearing in
this file, in chat, or inside the sandbox.

How it works:
- The PAT lives in the registered connection `custom.github-agy`
  (api_key, bearer_header, host generativelanguage.googleapis.com only).
- `ensure-credential` POSTs /v1beta/credentials on the Gemini API with the
  PAT surrogate string in the JSON body field `token`; the runtime swaps
  the surrogate for the real PAT on the approved request to
  generativelanguage.googleapis.com, so Google stores the real token in
  its server-managed credential (write-only, never returned).
- The Gemini API key (custom.gemini surrogate, x-goog-api-key header)
  authenticates the same request. Both surrogates ride one request.
- Antigravity environments then reference the stored credential by ID in
  the network allowlist for github.com / api.github.com, and Google's
  egress proxy injects `Authorization: Bearer <PAT>` on the wire.

Usage:
  python3 github_agy.py list-credentials
  python3 github_agy.py ensure-credential [--id github-defi-readonly]
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import (
    add_surrogate_to_request,
    dynamic_credential_entry,
    read_json_response,
)

BASE = "https://generativelanguage.googleapis.com/v1beta"
HOST = "generativelanguage.googleapis.com"
GEMINI_CONN = "custom.gemini"
GITHUB_CONN = "custom.github-agy"
DEFAULT_CRED_ID = "github-defi-readonly"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, body=None, timeout=60):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=headers,
                                     method=method)
    add_surrogate_to_request(request, GEMINI_CONN, allowed_hosts=[HOST])
    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,
                                                            timeout=timeout) as response:
            return {"http": response.status,
                    "elapsed_s": round(time.time() - started, 2),
                    "response": read_json_response(response)}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2),
                "response": payload}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time() - started, 2),
                "error": str(e)}


def public_view(cred):
    """Strip a credential object down to non-secret fields."""
    if not isinstance(cred, dict):
        return {"raw_type": type(cred).__name__}
    return {k: cred.get(k) for k in ("id", "name", "type", "status")
            if k in cred}


def list_credentials():
    result = call("GET", "/credentials")
    resp = result.get("response") or {}
    creds = resp.get("credentials") or resp.get("items") or []
    return {"http": result.get("http"), "elapsed_s": result.get("elapsed_s"),
            "credentials": [public_view(c) for c in creds],
            "error": result.get("error"),
            "response": resp if result.get("http") != 200 else None}


def ensure_credential(cred_id):
    listed = list_credentials()
    if listed.get("http") == 200:
        for c in listed["credentials"]:
            if c.get("id") == cred_id or c.get("name", "").endswith(cred_id):
                return {"action": "already_exists", "http": 200,
                        "credential": c}
    entry = dynamic_credential_entry(GITHUB_CONN)
    surrogate = str(entry["surrogate"]).strip()
    body = {"id": cred_id, "type": "bearer_token", "token": surrogate}
    result = call("POST", "/credentials", body=body)
    resp = result.get("response") or {}
    return {"action": "created", "http": result.get("http"),
            "elapsed_s": result.get("elapsed_s"),
            "credential": public_view(resp) if result.get("http") in (200, 201) else None,
            "error": result.get("error"),
            "response": resp if result.get("http") not in (200, 201) else None}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list-credentials")
    p_ensure = sub.add_parser("ensure-credential")
    p_ensure.add_argument("--id", default=DEFAULT_CRED_ID)
    args = parser.parse_args()

    if args.cmd == "list-credentials":
        print(json.dumps(list_credentials(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "ensure-credential":
        out = ensure_credential(args.id)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("http") in (200, 201) else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
