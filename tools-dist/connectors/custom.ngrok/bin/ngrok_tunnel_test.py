#!/usr/bin/env python3
"""Short-lived ngrok tunnel test backed by the custom.ngrok connection.

The real authtoken never appears here and is never read by Muse. This
script fetches the runtime surrogate for custom.ngrok and passes it to the
ngrok agent through the NGROK_AUTHTOKEN environment variable, which the
agent supports and which takes precedence over the config file
(https://ngrok.com/docs/agent/config/). Whether the tunnel comes online is
the proof of whether the surrogate route works for the agent's control
connection.

Test procedure:
1. Start a dummy HTTP server on 127.0.0.1:18080.
2. Start `ngrok http 18080` with NGROK_AUTHTOKEN set to the surrogate.
3. Poll http://127.0.0.1:4040/api/tunnels for up to ~30 seconds.
4. Report any tunnel (name, protocol, public_url) or the agent's exit and
   recent log lines, then stop both processes.

Usage:
  python3 ngrok_tunnel_test.py
"""
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry

PORT = 18080
API = "http://127.0.0.1:4040/api/tunnels"
TIMEOUT_S = 30


def main():
    entry = dynamic_credential_entry("custom.ngrok", "access_token")
    surrogate = str(entry["surrogate"]).strip()

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", PORT), http.server.SimpleHTTPRequestHandler
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()

    env = dict(os.environ)
    env["NGROK_AUTHTOKEN"] = surrogate
    proc = subprocess.Popen(
        ["ngrok", "http", str(PORT), "--log=stdout", "--log-format=json"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    log_lines = []

    def drain():
        for line in proc.stdout:
            log_lines.append(line.rstrip())

    threading.Thread(target=drain, daemon=True).start()

    result = {"online": False}
    try:
        deadline = time.time() + TIMEOUT_S
        while time.time() < deadline:
            if proc.poll() is not None:
                result["agent_exit_code"] = proc.returncode
                break
            try:
                with urllib.request.urlopen(API, timeout=3) as resp:
                    data = json.loads(resp.read().decode())
                tunnels = data.get("tunnels") or []
                if tunnels:
                    result["online"] = True
                    result["tunnels"] = [
                        {
                            "name": t.get("name"),
                            "proto": t.get("proto"),
                            "public_url": t.get("public_url"),
                        }
                        for t in tunnels
                    ]
                    break
            except Exception:
                pass
            time.sleep(1)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        server.shutdown()

    result["agent_log_tail"] = log_lines[-15:]
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["online"] else 1


if __name__ == "__main__":
    sys.exit(main())
