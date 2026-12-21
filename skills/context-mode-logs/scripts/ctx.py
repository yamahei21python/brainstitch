#!/usr/bin/env python3
"""Thin MCP client for the locally installed context-mode server.

Keeps large log/file output out of the conversation: index a big file
locally (SQLite FTS5 inside context-mode) and return only search hits,
or run a shell command in its sandbox and return only the summary.

Usage:
  ctx.py search-file <path> <query> [more queries...]
  ctx.py exec-shell <shell code> [intent]
  ctx.py stats
  ctx.py purge <source-label>
"""
import json
import os
import subprocess
import sys

BIN = os.path.expanduser(
    "~/workspace/tools/context-mode/node_modules/.bin/context-mode")


class Client:
    def __init__(self):
        self.p = subprocess.Popen(
            [BIN, "server", "--agent", "opencode"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self._id = 0
        self._call("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "muse-ctx", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def _call(self, method, params):
        self._id += 1
        self._send({"jsonrpc": "2.0", "id": self._id,
                    "method": method, "params": params})
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("context-mode server closed the connection")
        return json.loads(line)

    def tool(self, name, args):
        r = self._call("tools/call", {"name": name, "arguments": args})
        result = r.get("result", {})
        text = "\n".join(c.get("text", "")
                         for c in result.get("content", []))
        if result.get("isError"):
            raise RuntimeError(text or f"{name} failed")
        return text

    def close(self):
        self.p.terminate()


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, rest = argv[1], argv[2:]
    c = Client()
    try:
        if cmd == "search-file":
            path, queries = rest[0], rest[1:]
            label = "muse-" + os.path.basename(path)
            print(c.tool("ctx_index", {"path": os.path.abspath(path),
                                       "source": label}))
            print(c.tool("ctx_search", {"queries": queries,
                                        "source": label}))
        elif cmd == "exec-shell":
            args = {"language": "shell", "code": rest[0], "summary": True}
            if len(rest) > 1:
                args["intent"] = rest[1]
            print(c.tool("ctx_execute", args))
        elif cmd == "stats":
            print(c.tool("ctx_stats", {}))
        elif cmd == "purge":
            print(c.tool("ctx_purge", {"source": rest[0]}))
        else:
            print(__doc__)
            return 2
    finally:
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
