import argparse, json, sys, time, urllib.error, urllib.request
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")

def call(base, host, connector, path, body, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    req = urllib.request.Request(base + path, data=data, headers=headers, method="POST")
    add_surrogate_to_request(req, connector, allowed_hosts=[host])
    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as resp:
            return {"http": resp.status, "elapsed_s": round(time.time()-started, 2), "response": read_json_response(resp)}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try: payload = json.loads(raw)
        except json.JSONDecodeError: payload = {"raw": raw}
        return {"http": e.code, "elapsed_s": round(time.time()-started, 2), "response": payload}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time()-started, 2), "error": str(e)}

def main():
    p = argparse.ArgumentParser(); sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search"); s.add_argument("--query", required=True); s.add_argument("--max-results", type=int, default=5); s.add_argument("--depth", default="basic")
    e = sub.add_parser("extract"); e.add_argument("--url", required=True)
    a = p.parse_args()
    if a.cmd == "search":
        out = call("https://api.tavily.com", "api.tavily.com", "custom.tavily", "/search", {"query": a.query, "search_depth": a.depth, "max_results": a.max_results})
    else:
        out = call("https://api.tavily.com", "api.tavily.com", "custom.tavily", "/extract", {"urls": [a.url]})
    print(json.dumps(out, ensure_ascii=False))
if __name__ == "__main__": main()
