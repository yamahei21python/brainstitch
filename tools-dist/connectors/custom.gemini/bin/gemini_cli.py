#!/usr/bin/env python3
"""Run the Gemini CLI with the registered custom.gemini credential.

The real API key never appears here and is never read by Muse. This
wrapper fetches the hsurr surrogate for custom.gemini at runtime, passes
it to the Gemini CLI as GEMINI_API_KEY, and the egress layer swaps it for
the real key only on requests to generativelanguage.googleapis.com.

Usage:
  python3 gemini_cli.py -p "Reply with exactly: OK"
  python3 gemini_cli.py --version
All arguments are forwarded to the gemini CLI.
"""
import os
import subprocess
import sys

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry

GEMINI_BIN = os.path.expanduser("~/.local/bin/gemini")


def main():
    entry = dynamic_credential_entry("custom.gemini", "access_token")
    env = dict(os.environ)
    env["GEMINI_API_KEY"] = str(entry["surrogate"]).strip()
    env.setdefault("GEMINI_CLI_TRUST_WORKSPACE", "true")
    result = subprocess.run([GEMINI_BIN] + sys.argv[1:], env=env)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
