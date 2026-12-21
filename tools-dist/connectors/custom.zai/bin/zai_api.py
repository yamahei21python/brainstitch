#!/usr/bin/env python3
"""Z.ai (custom.zai) helper: chat completions via the registered credential.

The API key never appears here. dynamic_credentials places an hsurr:
surrogate in the Authorization header, and the runtime swaps in the real
credential only on the approved request to api.z.ai.

Usage:
  python3 zai_api.py chat --model glm-4.5-flash --prompt "Hello"
  python3 zai_api.py chat --model glm-4.7-flash --prompt "..." --disable-thinking
  python3 zai_api.py models-check   # calls each free Flash model once, short prompt
"""
import argparse
import json
import sys
import time
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

BASE = "https://api.z.ai/api/paas/v4"
FREE_MODELS = ["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def chat(model, prompt, max_tokens=300, disable_thinking=False, timeout=180):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
    }
    if disable_thinking:
        body["thinking"] = {"type": "disabled"}
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        BASE + "/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    add_surrogate_to_request(request, "custom.zai", allowed_hosts=["api.z.ai"])
    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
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


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_chat = sub.add_parser("chat")
    p_chat.add_argument("--model", default="glm-4.5-flash")
    p_chat.add_argument("--prompt", required=True)
    p_chat.add_argument("--max-tokens", type=int, default=300)
    p_chat.add_argument("--disable-thinking", action="store_true")
    p_chat.add_argument("--timeout", type=int, default=180)
    sub.add_parser("models-check")
    args = parser.parse_args()

    if args.cmd == "chat":
        result = chat(args.model, args.prompt, args.max_tokens, args.disable_thinking, args.timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.cmd == "models-check":
        for model in FREE_MODELS:
            result = chat(model, "Reply with exactly: OK", max_tokens=200, timeout=180)
            resp = result.get("response") or {}
            content = ""
            try:
                content = resp["choices"][0]["message"].get("content", "")[:80]
            except Exception:
                content = json.dumps(resp)[:160]
            print(json.dumps({
                "model": model,
                "http": result.get("http"),
                "elapsed_s": result.get("elapsed_s"),
                "usage": resp.get("usage"),
                "content_head": content,
                "error": result.get("error"),
            }, ensure_ascii=False))


if __name__ == "__main__":
    main()
