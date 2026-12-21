#!/usr/bin/env python3
"""Run opencode v2 with the PLaMo provider backed by custom.plamo.

The real PLaMo API key never appears here and is never read by Muse.
This wrapper fetches the hsurr surrogate for custom.plamo at runtime and
writes a temporary opencode.jsonc in the current directory defining an
OpenAI-compatible provider "plamo" whose apiKey is that surrogate, then
removes the file when the run ends. The egress layer swaps the surrogate
for the real key only on requests to api.platform.preferredai.jp.

Same pattern as the verified custom.gemini opencode wrapper:
- A config file in the working directory works; OPENCODE_CONFIG pointing
  at a temp file and --standalone both hung with no output.
- The child process needs stdin from DEVNULL, or opencode2 run waits
  for piped input and hangs silently.

Stale-leftover recovery (added 2026-11-03):
- A run killed with SIGKILL (runner stall/timeout kill, VM replacement)
  cannot run its finally-cleanup, so its generated opencode.jsonc used to
  stay behind and every later run in the same directory refused to start
  ("already exists"). Generated files now carry a first-line marker with
  this wrapper's pid, and at startup the wrapper distinguishes three
  cases for a pre-existing opencode.jsonc / opencode.json:
  1. Wrapper-generated (marker line, or the legacy plain-JSON shape whose
     only provider apiKey is an "hsurr:" surrogate) AND no live owner:
     stale leftover -> removed automatically, the run proceeds.
  2. Wrapper-generated but its pid / an opencode process in this
     directory is still alive: a concurrent run owns it -> refuse.
  3. Anything else: a user's own config -> refuse, never touch it.
- SIGTERM / SIGINT / SIGHUP are converted to SystemExit so the
  finally-cleanup still removes the generated file on graceful kills;
  SIGKILL leftovers are covered by the startup recovery above.

Usage (arguments are forwarded to opencode2):
  python3 opencode_plamo.py run --model plamo/plamo-3.1-prime "日本の首都を地名だけで答えて"
  python3 opencode_plamo.py models
"""
import json
import os
import re
import signal
import subprocess
import sys

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry

OPENCODE_BIN = os.path.expanduser("~/.opencode/bin/opencode2")
CONFIG_NAMES = ("opencode.jsonc", "opencode.json")
WRAPPER_PROVIDER = "plamo"
_MARKER = re.compile(r"^// muse-opencode-wrapper:([a-z0-9_-]+):v2 pid=(\d+)")
_LIVE_NEEDLES = ("/opencode2", "opencode_gemini.py", "opencode_zro.py",
                 "opencode_plamo.py", "opencode-zen.py")
_CLEANUP_LOG = os.path.expanduser(
    "~/workspace/opencode-runner/logs/stale-cleanups.jsonl")
MODELS = [
    "plamo-1.0-prime",
    "plamo-2.0-prime",
    "plamo-2.1-prime",
    "plamo-2.2-prime",
    "plamo-3.0-prime",
    "plamo-3.1-prime",
]


def _pid_alive(pid):
    """True if pid exists and still looks like an opencode wrapper run."""
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            cmd = fh.read().decode(errors="replace")
        if "opencode" not in cmd:
            return False
    except OSError:
        pass
    return True


def _live_opencode_here():
    """Pid of a live opencode/wrapper process whose cwd is this directory,
    else None. Ancestors of this process (e.g. the runner that launched
    this wrapper) and this process itself are excluded."""
    here = os.path.realpath(".")
    ancestors = set()
    pid = os.getpid()
    while pid > 1:
        ancestors.add(pid)
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:
                pid = int(fh.read().rsplit(b")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    try:
        entries = os.listdir("/proc")
    except OSError:
        return None
    for entry in entries:
        if not entry.isdigit():
            continue
        other = int(entry)
        if other in ancestors:
            continue
        try:
            if os.readlink(f"/proc/{other}/cwd") != here:
                continue
            with open(f"/proc/{other}/cmdline", "rb") as fh:
                cmd = fh.read().decode(errors="replace")
        except OSError:
            continue
        if any(n in cmd for n in _LIVE_NEEDLES):
            return other
    return None


def _generated_info(path):
    """Classify a pre-existing config file.

    Returns ("marker", pid) or ("legacy", None) when the file is one a
    muse opencode wrapper generated (any lane), else None. Legacy files
    are plain JSON whose only content is the $schema plus a single
    provider whose apiKey is an "hsurr:" surrogate -- a shape no real
    user config has, because real keys are never surrogates.
    """
    try:
        with open(path) as fh:
            text = fh.read()
    except OSError:
        return None
    m = _MARKER.match(text)
    if m:
        return ("marker", int(m.group(2)))
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != {"$schema", "provider"}:
        return None
    if data.get("$schema") != "https://opencode.ai/config.json":
        return None
    prov = data.get("provider")
    if not isinstance(prov, dict) or len(prov) != 1:
        return None
    entry = next(iter(prov.values()))
    if not isinstance(entry, dict):
        return None
    api_key = (entry.get("options") or {}).get("apiKey")
    if isinstance(api_key, str) and api_key.startswith("hsurr:"):
        return ("legacy", None)
    return None


def _log_cleanup(name, kind):
    try:
        os.makedirs(os.path.dirname(_CLEANUP_LOG), exist_ok=True)
        with open(_CLEANUP_LOG, "a") as fh:
            fh.write(json.dumps({
                "by": f"opencode wrapper ({WRAPPER_PROVIDER})",
                "cwd": os.getcwd(), "file": name, "kind": kind}) + "\n")
    except OSError:
        pass


def clear_config_blockers():
    """Remove stale wrapper leftovers; False means refuse to run."""
    for name in CONFIG_NAMES:
        if not os.path.exists(name):
            continue
        info = _generated_info(name) if name.endswith(".jsonc") else None
        if info is None:
            print(f"refusing to run: {name} already exists in this directory",
                  file=sys.stderr)
            return False
        kind, pid = info
        if kind == "marker" and pid is not None and _pid_alive(pid):
            print(f"refusing to run: {name} belongs to a live wrapper run "
                  f"(pid {pid})", file=sys.stderr)
            return False
        live = _live_opencode_here()
        if live is not None:
            print(f"refusing to run: an opencode process (pid {live}) is "
                  f"live in this directory and owns {name}", file=sys.stderr)
            return False
        try:
            os.remove(name)
        except OSError as e:
            print(f"refusing to run: could not remove stale {name}: {e}",
                  file=sys.stderr)
            return False
        print(f"removed stale wrapper-generated {name} left by an "
              f"interrupted run", file=sys.stderr)
        _log_cleanup(name, kind)
    return True


def main():
    if not clear_config_blockers():
        return 2
    entry = dynamic_credential_entry("custom.plamo", "access_token")
    surrogate = str(entry["surrogate"]).strip()
    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            "plamo": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "PLaMo",
                "options": {
                    "baseURL": "https://api.platform.preferredai.jp/v1",
                    "apiKey": surrogate,
                },
                "models": {m: {"name": m, "limit": {"context": 131072, "output": 16384}} for m in MODELS},
            }
        },
    }
    path = "opencode.jsonc"

    def _term(signum, _frame):
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _term)
    with open(path, "w") as f:
        f.write(f"// muse-opencode-wrapper:{WRAPPER_PROVIDER}:v2 "
                f"pid={os.getpid()}\n")
        json.dump(config, f)
    try:
        result = subprocess.run([OPENCODE_BIN] + sys.argv[1:], stdin=subprocess.DEVNULL)
        return result.returncode
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
