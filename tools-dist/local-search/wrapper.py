#!/usr/bin/env python3
"""Local search stack HTTP wrapper: SearXNG search relay + Trafilatura extract.

Binds ONLY to 127.0.0.1 and this VM's tailnet IPv4 address, on the same
port. Never 0.0.0.0, never the public internet. The tailnet address is
resolved at startup (tailscale ip -4), so a VM replacement that changes
the address is picked up by a service restart, not by editing a file.

Endpoints (GET):
  /health            -> {"ok": true, "searxng_up": bool}
  /search?q=...&n=5  -> {"query": str, "results": [{title, url, content, engine}]}
  /extract?url=...   -> {"url": str, "markdown": str, "length": int}
  /                  -> service info (no search performed)
"""
import argparse
import json
import re
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import trafilatura


def tailnet_ip():
    try:
        out = subprocess.run(["/opt/hatch/bin/tailscale", "ip"], capture_output=True, text=True, timeout=10)
        for line in out.stdout.splitlines():
            line = line.strip()
            if re.match(r"^\d+\.\d+\.\d+\.\d+$", line):
                return line
    except Exception:
        pass
    return None


class Handler(BaseHTTPRequestHandler):
    searx_url = "http://127.0.0.1:8888"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep stdout clean; errors still surface via status
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path == "/health":
            up = self._searx_up()
            self._send(200 if up else 503, {"ok": up, "searxng_up": up})
            return
        if parsed.path == "/":
            self._send(200, {"service": "search-stack-wrapper", "endpoints": ["/health", "/search?q=&n=", "/extract?url="]})
            return
        if parsed.path == "/search":
            q = (qs.get("q") or [""])[0].strip()
            if not q:
                self._send(400, {"error": "missing q"})
                return
            try:
                n = max(1, min(20, int((qs.get("n") or ["5"])[0])))
            except ValueError:
                n = 5
            try:
                url = self.searx_url + "/search?" + urllib.parse.urlencode(
                    {"q": q, "format": "json", "language": "auto"})
                with urllib.request.urlopen(url, timeout=40) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
            except Exception as e:
                self._send(502, {"error": f"searxng request failed: {e}"})
                return
            results = []
            for r in (data.get("results") or [])[:n]:
                results.append({"title": r.get("title", ""), "url": r.get("url", ""),
                                "content": r.get("content", ""), "engine": r.get("engine", "")})
            self._send(200, {"query": q, "results": results})
            return
        if parsed.path == "/extract":
            url = (qs.get("url") or [""])[0].strip()
            if not url or not url.startswith(("http://", "https://")):
                self._send(400, {"error": "missing or invalid url"})
                return
            try:
                # Fetch with curl, not urllib: in the systemd service's
                # network namespace Python urllib times out through the
                # egress proxy while curl succeeds (verified by probe).
                # trafilatura.fetch_url also ignores the proxy here, so
                # extract from the curl-downloaded HTML instead.
                fetched = subprocess.run(
                    ["curl", "-sS", "--max-time", "30", "-A", "Mozilla/5.0", url],
                    capture_output=True, timeout=40)
                if fetched.returncode != 0:
                    self._send(502, {"error": "fetch failed"})
                    return
                downloaded = fetched.stdout.decode("utf-8", "replace")
                md = trafilatura.extract(downloaded, output_format="markdown") or ""
            except Exception as e:
                self._send(502, {"error": f"extract failed: {e}"})
                return
            self._send(200, {"url": url, "markdown": md, "length": len(md)})
            return
        self._send(404, {"error": "not found"})

    def _searx_up(self):
        try:
            with urllib.request.urlopen(self.searx_url + "/healthz", timeout=5) as resp:
                return resp.status == 200
        except Exception:
            try:
                with urllib.request.urlopen(self.searx_url + "/?q=test&format=json", timeout=10) as resp:
                    return resp.status == 200
            except Exception:
                return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--searx-url", default="http://127.0.0.1:8888")
    ap.add_argument("--tailnet-ip", default=None)
    args = ap.parse_args()
    Handler.searx_url = args.searx_url.rstrip("/")
    tip = args.tailnet_ip or tailnet_ip()
    hosts = ["127.0.0.1"]
    if tip:
        hosts.append(tip)
    servers = []
    for host in hosts:
        try:
            srv = ThreadingHTTPServer((host, args.port), Handler)
        except OSError as e:
            # This VM's Tailscale client is outgoing-only: it accepts no
            # inbound connections, so the tailnet address cannot be bound
            # from inside this network namespace. Degrade to localhost
            # instead of crashing the service.
            print(f"WARNING: cannot bind http://{host}:{args.port} ({e}); skipping", flush=True)
            continue
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        servers.append(srv)
        print(f"listening on http://{host}:{args.port}", flush=True)
    if not tip:
        print("WARNING: no tailnet address resolved; localhost only", flush=True)
    try:
        import time
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
