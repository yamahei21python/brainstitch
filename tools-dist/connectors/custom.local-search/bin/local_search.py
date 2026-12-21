#!/usr/bin/env python3
"""Local search stack helper (custom.local-search).

Thin HTTP client over the local wrapper only; all search/extract logic
lives in ~/workspace/search-stack/app/wrapper.py, so there is one
implementation, not two.

Usage:
  python3 local_search.py search --query "text" [--n 5]
  python3 local_search.py read --url "https://example.com"
  python3 local_search.py health
Default base is the VM-local wrapper; pass --base to point at the
tailnet address instead, e.g. http://<tailnet-ip>:8899
"""
import argparse
import json
import sys
import urllib.parse
import urllib.request


def get(base, path, params):
    url = base.rstrip("/") + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8899")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search"); s.add_argument("--query", required=True); s.add_argument("--n", type=int, default=5)
    r = sub.add_parser("read"); r.add_argument("--url", required=True)
    sub.add_parser("health")
    a = p.parse_args()
    try:
        if a.cmd == "search":
            out = get(a.base, "/search", {"q": a.query, "n": a.n})
        elif a.cmd == "read":
            out = get(a.base, "/extract", {"url": a.url})
        else:
            out = get(a.base, "/health", {})
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
