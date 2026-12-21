#!/usr/bin/env python3
"""Gemini (custom.gemini) helper: model list and text generation.

The API key never appears here. dynamic_credentials places an hsurr:
surrogate in the x-goog-api-key header, and the runtime swaps in the real
credential only on the approved request to generativelanguage.googleapis.com.

Usage:
  python3 gemini_api.py models
  python3 gemini_api.py generate --model <model-id> --prompt "Hello"
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://generativelanguage.googleapis.com/v1beta"
HOST = "generativelanguage.googleapis.com"
CONNECTOR = "custom.gemini"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, body=None, timeout=120):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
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
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw}
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2), "response": payload}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time() - started, 2), "error": str(e)}


def list_models():
    result = call("GET", "/models")
    resp = result.get("response") or {}
    models = resp.get("models") or []
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "count": len(models),
        "names": [m.get("name", "") for m in models],
        "error": result.get("error"),
    }
    if result.get("http") != 200:
        summary["response"] = resp
    return summary


def generate(model, prompt, timeout=120):
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    result = call("POST", f"/models/{model}:generateContent", body=body, timeout=timeout)
    resp = result.get("response") or {}
    text = ""
    try:
        text = resp["candidates"][0]["content"]["parts"][0].get("text", "")
    except Exception:
        pass
    return {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "model": model,
        "text": text[:200],
        "usage": resp.get("usageMetadata"),
        "response": resp if result.get("http") != 200 else None,
        "error": result.get("error"),
    }


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("models")
    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--model", required=True)
    p_gen.add_argument("--prompt", required=True)
    p_gen.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    if args.cmd == "models":
        print(json.dumps(list_models(), ensure_ascii=False, indent=2))
    elif args.cmd == "generate":
        print(json.dumps(generate(args.model, args.prompt, args.timeout), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
