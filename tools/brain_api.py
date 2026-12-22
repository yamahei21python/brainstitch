"""API クライアント共通の署名（標準ライブラリのみ）。

X-Brain-Timestamp / X-Brain-Signature（HMAC-SHA256、token を鍵）を生成する。
client.py と worker_admin.py で共有する。
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import urllib.parse


def sign_headers(method: str, url: str, data: bytes | None, token: str,
                 now_epoch: int | None = None,
                 nonce: str | None = None) -> dict[str, str]:
    if not token:
        return {}
    parts = urllib.parse.urlsplit(url)
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    ts = int(time.time()) if now_epoch is None else int(now_epoch)
    nonce = nonce or secrets.token_urlsafe(16)
    body = data.decode("utf-8") if data else ""
    message = f"{ts}\n{nonce}\n{method}\n{path}\n{body}".encode("utf-8")
    sig = hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return {"X-Brain-Timestamp": str(ts),
            "X-Brain-Nonce": nonce,
            "X-Brain-Signature": f"sha256={sig}"}
