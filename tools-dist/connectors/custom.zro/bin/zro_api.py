#!/usr/bin/env python3
"""Zro (MoonMath) API helper: models list and a minimal chat completion.

The API key never appears here. dynamic_credentials places an hsurr:
surrogate in the Authorization Bearer header, and the runtime swaps in
the real credential only on the approved request to zro.moonmath.ai.

Auth (OpenAI-compatible, checked 2026-11-01):
Authorization: Bearer <api key>
  Base: https://zro.moonmath.ai/v1

Usage:
  python3 zro_api.py models
  python3 zro_api.py chat "Reply with exactly: OK" [model]
"""
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://zro.moonmath.ai"
HOST = "zro.moonmath.ai"
CONNECTOR = "custom.zro"
DEFAULT_MODEL = "deepseek-v4.1-flash"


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


def chat(prompt, model=DEFAULT_MODEL):
    result = call("POST", "/v1/chat/completions", {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 64,
    })
    resp = result.get("response") or {}
    summary = {"http": result.get("http"), "elapsed_s": result.get("elapsed_s"), "model": model}
    choices = resp.get("choices") or []
    if choices:
        summary["content"] = (choices[0].get("message") or {}).get("content")
    if resp.get("usage"):
        summary["usage"] = resp["usage"]
    if result.get("error"):
        summary["error"] = result["error"]
    if result.get("http") not in (200,):
        summary["response"] = resp
    return summary


def status():
    return call("GET", "/api/cli/status")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "models"
    if cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, indent=1))
    elif cmd == "models":
        print(json.dumps(models(), ensure_ascii=False, indent=1))
    elif cmd == "chat":
        prompt = sys.argv[2] if len(sys.argv) > 2 else "Reply with exactly: OK"
        model = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_MODEL
        print(json.dumps(chat(prompt, model), ensure_ascii=False, indent=1))
    else:
        print("usage: zro_api.py models | chat <prompt> [model]")
        sys.exit(2)
