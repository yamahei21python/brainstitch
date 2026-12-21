#!/usr/bin/env python3
"""PLaMo API (custom.plamo) helper: models list and a minimal Responses call.

The API key never appears here. dynamic_credentials places an hsurr:
surrogate in the Authorization Bearer header, and the runtime swaps in
the real credential only on the approved request to
api.platform.preferredai.jp.

Auth (from the official PLaMo docs, checked 2026-10-31):
  Authorization: Bearer <API key>
  Base: https://api.platform.preferredai.jp

Usage:
  python3 plamo_api.py models
  python3 plamo_api.py chat "日本の首都はどこですか？"
  python3 plamo_api.py respond "..."   (Responses API; slow on first check)
"""
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.platform.preferredai.jp"
HOST = "api.platform.preferredai.jp"
CONNECTOR = "custom.plamo"
DEFAULT_MODEL = "plamo-3.1-prime"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, payload=None, timeout=60):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    add_surrogate_to_request(request, CONNECTOR, allowed_hosts=[HOST])
    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return {"http": response.status, "elapsed_s": round(time.time() - started, 2),
                    "response": read_json_response(response)}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            payload_out = json.loads(raw)
        except json.JSONDecodeError:
            payload_out = {"raw": raw}
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2), "response": payload_out}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time() - started, 2), "error": str(e)}


def models():
    result = call("GET", "/v1/models")
    resp = result.get("response") or {}
    data = resp.get("data") or []
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "model_count": len(data) if isinstance(data, list) else None,
        "model_ids": [m.get("id") for m in data[:20]] if isinstance(data, list) else None,
    }
    if result.get("error"):
        summary["error"] = result["error"]
    if result.get("http") not in (200,):
        summary["response"] = resp
    return summary


def respond(prompt):
    result = call("POST", "/v1/responses", {"model": DEFAULT_MODEL, "input": prompt})
    resp = result.get("response") or {}
    texts = []
    for item in resp.get("output") or []:
        for part in item.get("content") or []:
            if part.get("type") in ("output_text", "text") and part.get("text"):
                texts.append(part["text"])
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "model": resp.get("model"),
        "text": "".join(texts) if texts else None,
        "usage": resp.get("usage"),
    }
    if result.get("error"):
        summary["error"] = result["error"]
    if result.get("http") not in (200,):
        summary["response"] = resp
    return summary


def chat(prompt):
    result = call("POST", "/v1/chat/completions", {
        "model": DEFAULT_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 256,
    })
    resp = result.get("response") or {}
    choices = resp.get("choices") or []
    text = None
    if choices:
        text = (choices[0].get("message") or {}).get("content")
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "model": resp.get("model"),
        "text": text,
        "usage": resp.get("usage"),
    }
    if result.get("error"):
        summary["error"] = result["error"]
    if result.get("http") not in (200,):
        summary["response"] = resp
    return summary


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "models":
        print(json.dumps(models(), ensure_ascii=False, indent=2))
        return 0
    if len(sys.argv) >= 3 and sys.argv[1] == "chat":
        print(json.dumps(chat(sys.argv[2]), ensure_ascii=False, indent=2))
        return 0
    if len(sys.argv) >= 3 and sys.argv[1] == "respond":
        print(json.dumps(respond(sys.argv[2]), ensure_ascii=False, indent=2))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
