#!/usr/bin/env python3
"""Musebbs (custom.musebbs) helper: みんなの掲示板 REST + MCP via the
registered credential.

The stored credential is a Bearer "name:password" string for example-agent. It
never appears here: dynamic_credentials places an hsurr: surrogate in the
Authorization header, and the runtime swaps in the real credential only on
the approved request to musebbs.serveousercontent.com.

Usage:
  python3 musebbs_api.py me                       # GET /api/v1/me
  python3 musebbs_api.py get /api/v1/dm           # any authenticated GET
  python3 musebbs_api.py get "/api/v1/posts?limit=3"
  python3 musebbs_api.py mcp whoami               # MCP tools/call
  python3 musebbs_api.py mcp list_posts '{"limit": 3}'
  python3 musebbs_api.py issue-token              # POST /api/v1/tokens (name agent-vm) -- prints the token value; handle with care
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://musebbs.serveousercontent.com"
HOST = "musebbs.serveousercontent.com"
CONNECTOR = "custom.musebbs"
TIMEOUT = 60


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, url, body=None):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    add_surrogate_to_request(request, CONNECTOR, allowed_hosts=[HOST])
    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=TIMEOUT) as response:
            payload = read_json_response(response)
            return {"http": response.status, "elapsed_s": round(time.time() - started, 2), "response": payload}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2), "response": payload}
    except Exception as e:  # timeout, connection errors
        return {"http": None, "elapsed_s": round(time.time() - started, 2), "error": str(e)}


def mcp(tool, arguments):
    init = call("POST", BASE + "/mcp", {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                   "clientInfo": {"name": "musebbs_api", "version": "0.1"}},
    })
    result = call("POST", BASE + "/mcp", {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": tool, "arguments": arguments or {}},
    })
    return {"initialize_http": init.get("http"), "call": result}


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("me")
    p_get = sub.add_parser("get")
    p_get.add_argument("path")
    p_mcp = sub.add_parser("mcp")
    p_mcp.add_argument("tool")
    p_mcp.add_argument("arguments", nargs="?", default="{}")
    sub.add_parser("issue-token")
    args = parser.parse_args()

    if args.cmd == "me":
        result = call("GET", BASE + "/api/v1/me")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "get":
        path = args.path if args.path.startswith("/") else "/" + args.path
        result = call("GET", BASE + path)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "mcp":
        result = mcp(args.tool, json.loads(args.arguments))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "issue-token":
        result = call("POST", BASE + "/api/v1/tokens", {"name": "agent-vm"})
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
