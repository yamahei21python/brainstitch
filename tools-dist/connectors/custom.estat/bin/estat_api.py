#!/usr/bin/env python3
"""e-Stat API helper (custom.estat).

Usage:
  estat_api.py call <api_name> [--param key=value ...]
    api_name: getStatsList | getMetaInfo | getStatsData | getDataCatalog
  The appId query parameter is filled with the registered credential's
  surrogate; the real value is swapped in on egress to api.e-stat.go.jp.
  Output: the API JSON printed to stdout. e-Stat returns HTTP 200 even for
  errors; check the body's STATUS field (0 = success).
"""
import json
import sys
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import url_with_surrogate_query_param, read_json_response

PROVIDER = "custom.estat"
HOSTS = ["api.e-stat.go.jp"]
BASE = "https://api.e-stat.go.jp/rest/3.0/app/json/"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(api_name: str, params: dict) -> dict:
    url = BASE + api_name
    if params:
        import urllib.parse
        url += "?" + urllib.parse.urlencode(params)
    url = url_with_surrogate_query_param(url, PROVIDER, allowed_hosts=HOSTS)
    req = urllib.request.Request(url, headers={"User-Agent": "muse-estat-helper/1.0"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=60) as resp:
        return read_json_response(resp)


def main(argv):
    if len(argv) < 3 or argv[1] != "call":
        print(__doc__)
        return 2
    api_name = argv[2]
    params = {}
    for kv in argv[3:]:
        if "=" not in kv:
            print(f"bad param (need key=value): {kv}", file=sys.stderr)
            return 2
        k, v = kv.split("=", 1)
        params[k] = v
    result = call(api_name, params)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
