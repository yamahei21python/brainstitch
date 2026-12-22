#!/usr/bin/env python3
"""Call the opencode v2 server running on the user's Mac over Tailscale.

Transport: this VM is joined to the user's tailnet (device name "muse").
Ordinary networking does not reach the tailnet; requests go through the
runtime HTTP proxy with its port changed to 3130. The proxy URL (incl. its
token) is read from the environment at call time and never stored.

Auth (v2, since 2026-11-05): the server requires HTTP Basic auth with
user "opencode" and a fixed password set via OPENCODE_SERVER_PASSWORD
in the Mac's LaunchAgent. The password lives in ../server-password
(chmod 600, next to this connector's docs) and is read at call time.

v2 API notes: everything lives under /api/, most responses wrap their
payload in {"data": ...}, messages are flat objects discriminated by
"type" ("user" / "assistant" / "idle" / ...), and an assistant turn is
complete when its message has time.completed (or finish) set.

Usage:
  opencode_api.py health
  opencode_api.py sessions
  opencode_api.py new [--title T]
  opencode_api.py prompt <text> [--session SID] [--model PROVIDER/MODEL] [--timeout SEC]
  opencode_api.py messages <session-id>
  opencode_api.py abort <session-id>
"""
import base64
import json
import os
import sys
import time
import urllib.request

BASE = os.environ.get("OPENCODE_BASE", "")  # 必須: http://<tailnet-ip>:4096 形式
PASSWORD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "server-password")


def _auth_header():
    try:
        with open(PASSWORD_FILE) as f:
            pw = f.read().strip()
    except OSError:
        return {}
    if not pw:
        return {}
    token = base64.b64encode(f"opencode:{pw}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _opener():
    https_proxy = os.environ.get("HTTPS_PROXY", "")
    proxy = https_proxy.rsplit(":", 1)[0] + ":3130" if https_proxy else None
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


def call(method, path, body=None, timeout=30):
    if not BASE:
        raise SystemExit("OPENCODE_BASE is required (e.g. http://<tailnet-ip>:4096)")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", **_auth_header()}
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers=headers)
    with _opener().open(req, timeout=timeout) as resp:
        raw = resp.read().decode()
    return json.loads(raw) if raw.strip() else None


def _data(resp):
    if isinstance(resp, dict) and "data" in resp:
        return resp["data"]
    return resp


def cmd_health(_args=None):
    print(json.dumps(call("GET", "/api/info"), ensure_ascii=False))


def cmd_sessions(_args=None):
    rows = _data(call("GET", "/api/session")) or []
    for s in rows:
        t = s.get("time") or {}
        print(s.get("id"), "|", s.get("title", ""), "|",
              t.get("updated") or t.get("created"))


def new_session(title=None, model=None):
    body = {}
    if title:
        body["title"] = title
    if model:
        provider, _, mid = model.partition("/")
        body["model"] = {"providerID": provider, "id": mid}
    s = _data(call("POST", "/api/session", body))
    return s["id"]


def cmd_new(args):
    title = None
    if "--title" in args:
        title = args[args.index("--title") + 1]
    print(new_session(title))


def _msg_text(m):
    if m.get("type") == "user":
        return m.get("text", "")
    if m.get("type") == "assistant":
        return "".join(p.get("text", "") for p in m.get("content", [])
                       if p.get("type") == "text")
    return ""


def _assistant_turns(messages):
    out = []
    for m in messages or []:
        if m.get("type") != "assistant":
            continue
        done = bool((m.get("time") or {}).get("completed") or m.get("finish"))
        model = m.get("model") or {}
        out.append({"finish": m.get("finish"), "done": done,
                    "error": m.get("error"),
                    "model": model.get("id") if isinstance(model, dict) else model,
                    "text": _msg_text(m)})
    return out


def cmd_prompt(args):
    timeout = 600
    if "--timeout" in args:
        timeout = int(args[args.index("--timeout") + 1])
    sid = None
    if "--session" in args:
        sid = args[args.index("--session") + 1]
    model = None
    if "--model" in args:
        model = args[args.index("--model") + 1]
    text = args[0]
    if sid is None:
        sid = new_session(model=model)
    elif model:
        provider, _, mid = model.partition("/")
        call("POST", f"/api/session/{sid}/model",
             {"model": {"providerID": provider, "id": mid}})
    print("session:", sid, file=sys.stderr)
    call("POST", f"/api/session/{sid}/prompt", {"text": text})
    deadline = time.time() + timeout
    last = []
    while time.time() < deadline:
        time.sleep(10)
        msgs = _data(call("GET", f"/api/session/{sid}/message"))
        last = _assistant_turns(msgs)
        if last and (last[-1]["done"] or last[-1]["error"]):
            print(json.dumps(last[-1], ensure_ascii=False))
            return
    print(json.dumps({"finish": None, "note": "timed out waiting for the model",
                      "last": last}, ensure_ascii=False))
    sys.exit(2)


def cmd_messages(args):
    msgs = _data(call("GET", f"/api/session/{args[0]}/message"))
    for m in msgs or []:
        text = _msg_text(m)
        print(f"[{m.get('type')}] finish={m.get('finish')}\n{text}\n")


def cmd_abort(args):
    print(call("POST", f"/api/session/{args[0]}/interrupt", {}))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd, args = sys.argv[1], sys.argv[2:]
    {"health": cmd_health, "sessions": cmd_sessions, "new": cmd_new,
     "prompt": cmd_prompt, "messages": cmd_messages, "abort": cmd_abort}[cmd](args)


if __name__ == "__main__":
    main()
