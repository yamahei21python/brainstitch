"""client.py の HTTP API 往復テスト（ローカル mock server、外部依存なし）。"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
import client  # noqa: E402
import client_core  # noqa: E402


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


DESIRED = {
    "schema": 1,
    "commit": "abc1234",
    "agent": "TestMuse",
    "hooks": [{
        "id": "muse-brain-heal", "poll_sec": 300,
        "script_sha256": sha("heal"),
    }],
    "core_files": [{
        "key": "AGENTS.md", "sha256": sha("agents"),
        "method": "symlink", "source": "build/AGENTS.TestMuse.md",
    }],
    "scripts": [{"path": "tools-dist/hooks/tool.sh",
                 "sha256": sha("tool v1")}],
}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # noqa: D401 - 標準出力を汚さない
        pass

    def _state(self):
        return self.server.state

    def _send(self, code: int, payload: dict | None = None,
              headers: dict | None = None) -> None:
        raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if raw:
            self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        st = self._state()
        st["requests"].append({
            "method": "GET", "path": self.path,
            "authorization": self.headers.get("Authorization"),
            "if_none_match": self.headers.get("If-None-Match"),
            "signature": self.headers.get("X-Brain-Signature"),
            "timestamp": self.headers.get("X-Brain-Timestamp"),
            "nonce": self.headers.get("X-Brain-Nonce"),
        })
        if st.get("fail_code"):
            self._send(st["fail_code"], {"error": "boom"})
            return
        if self.path.startswith("/v1/desired"):
            etag = '"etag-test-1"'
            if self.headers.get("If-None-Match") == etag:
                self._send(304, headers={"ETag": etag})
                return
            self._send(200, st["desired"], headers={"ETag": etag})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        st = self._state()
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        st["requests"].append({
            "method": "POST", "path": self.path,
            "authorization": self.headers.get("Authorization"),
            "signature": self.headers.get("X-Brain-Signature"),
            "timestamp": self.headers.get("X-Brain-Timestamp"),
        })
        if st.get("fail_code"):
            self._send(st["fail_code"], {"error": "boom"})
            return
        st["posted"] = body
        self._send(201, {"ok": True, "id": 1, "agent": body.get("agent"),
                         "conformance": body.get("conformance")})


class _Server:
    def __init__(self, fail_code: int | None = None):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.state = {
            "desired": DESIRED, "requests": [], "posted": None,
            "fail_code": fail_code,
        }
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    @property
    def state(self) -> dict:
        return self.httpd.state

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class TestClientApi(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _cfg(self, base: str, repo: Path | None = None) -> client.Config:
        return client.Config(
            agent="TestMuse", api_base=base, token="tok-secret",
            repo=repo or Path("/nonexistent-repo"), home=self.home,
            timeout=5.0)

    def test_fetch_desired_from_api_sends_bearer(self):
        with _Server() as srv:
            cfg = self._cfg(srv.base)
            desired, source = client.fetch_desired(cfg)
            self.assertEqual(source, "api")
            self.assertEqual(desired["commit"], "abc1234")
            req = srv.state["requests"][0]
            self.assertEqual(req["authorization"], "Bearer tok-secret")
            self.assertIn("agent=TestMuse", req["path"])

    def test_etag_cache_sends_if_none_match_and_uses_304_cache(self):
        with _Server() as srv:
            cfg = self._cfg(srv.base)
            first, source = client.fetch_desired(cfg)
            self.assertEqual(source, "api")
            self.assertEqual(first["commit"], "abc1234")
            second, source2 = client.fetch_desired(cfg)
            self.assertEqual(source2, "api")
            self.assertEqual(second, first)
            reqs = srv.state["requests"]
            self.assertEqual(len(reqs), 2)
            self.assertIsNone(reqs[0]["if_none_match"])
            self.assertEqual(reqs[1]["if_none_match"], '"etag-test-1"')
            self.assertTrue(reqs[0]["signature"].startswith("sha256="))
            self.assertTrue(reqs[0]["timestamp"].isdigit())
            self.assertGreaterEqual(len(reqs[0]["nonce"]), 16)
            self.assertNotEqual(reqs[0]["nonce"], reqs[1]["nonce"])

    def test_fetch_desired_falls_back_to_local_on_api_error(self):
        with _Server(fail_code=500) as srv, tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "desired").mkdir()
            (repo / "desired" / "TestMuse.json").write_text(
                json.dumps(DESIRED), encoding="utf-8")
            cfg = self._cfg(srv.base, repo=repo)
            desired, source = client.fetch_desired(cfg)
            self.assertTrue(source.startswith("local:"), source)
            self.assertEqual(desired["agent"], "TestMuse")

    def test_fetch_desired_raises_without_fallback_and_hides_token(self):
        with _Server(fail_code=401) as srv:
            cfg = self._cfg(srv.base)
            with self.assertRaises(client.ClientError) as ctx:
                client.fetch_desired(cfg)
            self.assertIn("HTTP 401", str(ctx.exception))
            self.assertNotIn("tok-secret", str(ctx.exception))

    def test_report_status_posts_payload_without_token(self):
        with _Server() as srv:
            cfg = self._cfg(srv.base)
            status = {
                "schema": 1, "agent": "TestMuse",
                "reported_at": "2026-12-21T00:01:00Z",
                "desired_commit": "abc1234", "desired_source": "api",
                "conformance": "ok", "drifts": [],
                "measured": {"scripts": [], "core_files": [], "hooks": []},
                "client": {"version": client.CLIENT_VERSION},
            }
            result = client.report_status(cfg, status, dry_run=False)
            self.assertTrue(result["ok"])
            posted = srv.state["posted"]
            self.assertEqual(posted["agent"], "TestMuse")
            self.assertNotIn("tok-secret", json.dumps(posted))
            for key in client.FORBIDDEN_KEYS:
                self.assertNotIn(f'"{key}"', json.dumps(posted))
            client.assert_no_body(posted)
            req = srv.state["requests"][-1]
            self.assertEqual(req["authorization"], "Bearer tok-secret")

    def test_report_status_http_error_is_client_error(self):
        with _Server(fail_code=403) as srv:
            cfg = self._cfg(srv.base)
            status = {"schema": 1, "agent": "TestMuse", "drifts": []}
            with self.assertRaises(client.ClientError) as ctx:
                client.report_status(cfg, status, dry_run=False)
            self.assertIn("HTTP 403", str(ctx.exception))
            self.assertNotIn("tok-secret", str(ctx.exception))


class TestHttpSendTransport(unittest.TestCase):
    """requests 優先・urllib 縮退・エラー正規化（proxy 経由の途中切断対策）。"""

    def _fake_requests(self, status=200, body=b"{}", headers=None,
                       exc=None):
        fake = mock.Mock()
        fake.RequestException = type("RequestException", (Exception,), {})
        if exc is not None:
            fake.request.side_effect = fake.RequestException(str(exc))
        else:
            resp = mock.Mock(status_code=status, content=body)
            resp.headers = headers or {}
            fake.request.return_value = resp
        return fake

    def test_requests_preferred_when_available(self):
        fake = self._fake_requests(body=b'{"ok": true}',
                                   headers={"ETag": '"e1"'})
        with mock.patch.object(client_core, "requests", fake), \
                mock.patch("urllib.request.urlopen") as urlopen:
            code, headers, body = client._http_send(
                "GET", "https://example.invalid/v1/desired?agent=X",
                {"Authorization": "Bearer tok"}, None, 5.0)
        self.assertEqual((code, body), (200, b'{"ok": true}'))
        self.assertEqual(headers.get("ETag"), '"e1"')
        urlopen.assert_not_called()
        _args, kwargs = fake.request.call_args
        self.assertEqual(kwargs["timeout"], 5.0)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer tok")

    def test_requests_http_error_status_returned_not_raised(self):
        fake = self._fake_requests(status=404, body=b'{"error": "x"}')
        with mock.patch.object(client_core, "requests", fake):
            code, _headers, _body = client._http_send(
                "GET", "https://example.invalid/v1/desired", {}, None, 5.0)
        self.assertEqual(code, 404)

    def test_requests_network_error_normalized_without_token(self):
        fake = self._fake_requests(exc="connection reset")
        with mock.patch.object(client_core, "requests", fake):
            with self.assertRaises(client.ClientError) as ctx:
                client._http_send(
                    "GET", "https://example.invalid/v1/desired?agent=X",
                    {"Authorization": "Bearer tok-secret"}, None, 5.0)
        self.assertIn("GET /v1/desired: network error", str(ctx.exception))
        self.assertNotIn("tok-secret", str(ctx.exception))

    def _redirect_fake(self, locations):
        fake = mock.Mock()
        fake.RequestException = type("RequestException", (Exception,), {})
        responses = []
        for loc in locations:
            resp = mock.Mock(status_code=302, content=b"")
            resp.headers = {"Location": loc}
            responses.append(resp)
        final = mock.Mock(status_code=200, content=b'{"ok": true}')
        final.headers = {}
        responses.append(final)
        fake.request.side_effect = responses
        return fake

    _SENSITIVE = {"Authorization": "Bearer <redacted>",
                  "X-Brain-Signature": "sha256=x",
                  "X-Brain-Timestamp": "1", "X-Brain-Nonce": "n",
                  "If-None-Match": '"e1"', "Accept": "application/json"}

    def test_redirect_cross_origin_strips_auth_and_signature(self):
        fake = self._redirect_fake(["https://other.invalid/v1/desired"])
        with mock.patch.object(client_core, "requests", fake):
            code, _h, _b = client._http_send(
                "GET", "https://example.invalid/v1/desired?agent=X",
                dict(self._SENSITIVE), None, 5.0)
        self.assertEqual(code, 200)
        first, second = fake.request.call_args_list
        self.assertFalse(first.kwargs["allow_redirects"])
        self.assertIn("Authorization", first.kwargs["headers"])
        for key in ("Authorization", "X-Brain-Signature",
                    "X-Brain-Timestamp", "X-Brain-Nonce", "If-None-Match"):
            self.assertNotIn(key, second.kwargs["headers"])
        self.assertIn("Accept", second.kwargs["headers"])

    def test_redirect_same_origin_keeps_auth_strips_signature(self):
        fake = self._redirect_fake(["/v2/desired"])
        with mock.patch.object(client_core, "requests", fake):
            client._http_send(
                "GET", "https://example.invalid/v1/desired",
                dict(self._SENSITIVE), None, 5.0)
        second = fake.request.call_args_list[1]
        self.assertIn("Authorization", second.kwargs["headers"])
        self.assertNotIn("X-Brain-Signature", second.kwargs["headers"])

    def test_network_error_hides_url_query_and_proxy(self):
        fake = self._fake_requests(
            exc="proxy http://user:pass@proxy.invalid:8080 failed for "
                "https://example.invalid/v1/desired?agent=SecretAgent")
        with mock.patch.object(client_core, "requests", fake):
            with self.assertRaises(client.ClientError) as ctx:
                client._http_send(
                    "GET", "https://example.invalid/v1/desired?agent=X",
                    {}, None, 5.0)
        msg = str(ctx.exception)
        self.assertIn("GET /v1/desired: network error", msg)
        for leaked in ("proxy.invalid", "SecretAgent", "user:pass",
                       "example.invalid"):
            self.assertNotIn(leaked, msg)

    def test_urllib_fallback_when_requests_missing(self):
        with _Server() as srv, mock.patch.object(client_core, "requests", None):
            cfg = client.Config(
                agent="TestMuse", api_base=srv.base, token="tok-secret",
                repo=Path("/nonexistent-repo"),
                home=Path(tempfile.mkdtemp()), timeout=5.0)
            desired, source = client.fetch_desired(cfg)
            self.assertEqual(source, "api")
            self.assertEqual(desired["commit"], "abc1234")


if __name__ == "__main__":
    unittest.main()
