#!/usr/bin/env python3
"""Run the Hugging Face CLI with the registered custom.huggingface credential.

The real access token never appears here and is never read by Muse. This
wrapper fetches the hsurr surrogate for custom.huggingface at runtime,
passes it to the hf CLI as HF_TOKEN, and the egress layer swaps it for the
real token only on requests to huggingface.co. Nothing is stored on disk,
so `hf auth whoami` through this wrapper does not create a local login
file. Plain `hf auth whoami` without the wrapper stays Not logged in.

Usage:
  python3 hf_cli.py auth whoami
  python3 hf_cli.py --version
All arguments are forwarded to the hf CLI.
"""
import os
import subprocess
import sys

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry

HF_BIN = os.path.expanduser("~/.local/bin/hf")


def main():
    entry = dynamic_credential_entry("custom.huggingface", "access_token")
    env = dict(os.environ)
    env["HF_TOKEN"] = str(entry["surrogate"]).strip()
    result = subprocess.run([HF_BIN] + sys.argv[1:], env=env, stdin=subprocess.DEVNULL)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
