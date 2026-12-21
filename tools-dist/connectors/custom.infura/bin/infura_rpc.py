#!/usr/bin/env python3
"""Infura (custom.infura) helper: JSON-RPC calls via the registered API key.

Auth: the API key sits in the URL path — https://<network>.infura.io/v3/<KEY>.
The key never appears here; url_with_surrogate_path_segment places an hsurr:
surrogate in the path, and the runtime swaps the real key in only on approved
requests to the registered *.infura.io hosts.

Usage:
  python3 infura_rpc.py check                  # Base: eth_chainId + eth_blockNumber
  python3 infura_rpc.py call <base|eth|arb> <method> [params-json]
"""
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import dynamic_credential_entry, read_json_response

CONNECTOR = "custom.infura"
NETWORKS = {
    "base": "base-mainnet.infura.io",
    "eth": "mainnet.infura.io",
    "arb": "arbitrum-mainnet.infura.io",
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def rpc(network, method, params=None, timeout=30):
    host = NETWORKS[network]
    # NOTE: the surrogate must be substituted RAW. Percent-encoding it (as
    # url_with_surrogate_path_segment does) breaks the runtime swap: the
    # encoded placeholder is forwarded as-is and Infura answers
    # 'invalid project id'. Diagnosed 2026-11-02 (encoded 401 vs raw 200).
    surrogate = str(dynamic_credential_entry(CONNECTOR, "access_token")["surrogate"]).strip()
    url = f"https://{host}/v3/{surrogate}"
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or []}).encode()
    request = urllib.request.Request(url, data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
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
            payload = {"raw": raw[:300]}
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2), "response": payload}
    except Exception as e:
        return {"http": None, "elapsed_s": round(time.time() - started, 2), "error": str(e)}


def check():
    cid = rpc("base", "eth_chainId")
    blk = rpc("base", "eth_blockNumber")
    def result(r):
        return (r.get("response") or {}).get("result")
    chain_id = result(cid)
    block = result(blk)
    return {
        "chain_id_hex": chain_id,
        "chain_id": int(chain_id, 16) if isinstance(chain_id, str) else None,
        "block_number": int(block, 16) if isinstance(block, str) else None,
        "http_chainId": cid.get("http"),
        "http_blockNumber": blk.get("http"),
        "error": cid.get("error") or blk.get("error"),
        "ok": chain_id == "0x2105" and isinstance(block, str),
    }


def main(argv):
    if len(argv) >= 2 and argv[1] == "check":
        print(json.dumps(check(), ensure_ascii=False, indent=2))
        return 0
    if len(argv) >= 4 and argv[1] == "call":
        params = json.loads(argv[4]) if len(argv) >= 5 else []
        print(json.dumps(rpc(argv[2], argv[3], params), ensure_ascii=False, indent=2))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
