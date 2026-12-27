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
sys.path.insert(0, str(REPO_ROOT / "tests"))
import client  # noqa: E402
import client_core  # noqa: E402
from test_client import make_deploy_repo  # noqa: E402


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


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
            self._send(st["fail_code"], {"error": st.get("fail_error", "boom")})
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
            self._send(st["fail_code"], {"error": st.get("fail_error", "boom")})
            return
        st["posted"] = body
        self._send(201, {"ok": True, "id": 1, "agent": body.get("agent"),
                         "conformance": body.get("conformance")})


class _Server:
    def __init__(self, fail_code: int | None = None,
                 fail_error: str = "boom"):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.state = {
            "requests": [], "posted": None,
            "fail_code": fail_code, "fail_error": fail_error,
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

    def test_fetch_desired_does_not_touch_network(self):
        """desired は deploy clone のローカル生成。API へは問い合わせない。"""
        with _Server() as srv, tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "deploy"
            make_deploy_repo(repo)
            cfg = self._cfg(srv.base, repo=repo)
            cfg.deploy_repo = repo
            desired, source = client.fetch_desired(cfg)
            self.assertTrue(source.startswith("deploy:"), source)
            self.assertEqual(desired["agent"], "TestMuse")
            self.assertEqual(srv.state["requests"], [])

    def test_fetch_desired_errors_without_deploy_repo(self):
        cfg = self._cfg("http://127.0.0.1:1")
        cfg.deploy_repo = Path("/nonexistent-deploy-repo")
        with self.assertRaises(client.ClientError) as ctx:
            client.fetch_desired(cfg)
        self.assertIn("deploy repo not found", str(ctx.exception))
        self.assertNotIn("tok-secret", str(ctx.exception))

    def test_fetch_desired_unknown_agent_is_client_error(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "deploy"
            make_deploy_repo(repo)
            cfg = self._cfg("http://127.0.0.1:1", repo=repo)
            cfg.deploy_repo = repo
            cfg.agent = "GhostMuse"
            with self.assertRaises(client.ClientError) as ctx:
                client.fetch_desired(cfg)
            self.assertIn("desired generation failed", str(ctx.exception))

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
            self.assertEqual(ctx.exception.status, 403)
            self.assertEqual(ctx.exception.code, "boom")
            self.assertNotIn("tok-secret", str(ctx.exception))

    def test_report_status_503_keeps_reason_code_for_retry_classification(self):
        with _Server(fail_code=503, fail_error="d1_unavailable") as srv:
            cfg = self._cfg(srv.base)
            status = {"schema": 1, "agent": "TestMuse", "drifts": []}
            with self.assertRaises(client.ClientError) as ctx:
                client.report_status(cfg, status, dry_run=False)
            self.assertEqual(ctx.exception.status, 503)
            self.assertEqual(ctx.exception.code, "d1_unavailable")
            self.assertIn("HTTP 503", str(ctx.exception))
            self.assertIn("d1_unavailable", str(ctx.exception))
            self.assertNotIn("tok-secret", str(ctx.exception))

    def test_report_status_400_is_payload_error_not_temporary(self):
        with _Server(fail_code=400, fail_error="unknown field") as srv:
            cfg = self._cfg(srv.base)
            status = {"schema": 1, "agent": "TestMuse", "drifts": []}
            with self.assertRaises(client.ClientError) as ctx:
                client.report_status(cfg, status, dry_run=False)
            self.assertEqual(ctx.exception.status, 400)
            self.assertEqual(ctx.exception.code, "unknown field")
            self.assertIn("HTTP 400", str(ctx.exception))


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
                "GET", "https://example.invalid/v1/status?agent=X",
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
                "GET", "https://example.invalid/v1/status", {}, None, 5.0)
        self.assertEqual(code, 404)

    def test_requests_network_error_normalized_without_token(self):
        fake = self._fake_requests(exc="connection reset")
        with mock.patch.object(client_core, "requests", fake):
            with self.assertRaises(client.ClientError) as ctx:
                client._http_send(
                    "GET", "https://example.invalid/v1/status?agent=X",
                    {"Authorization": "Bearer tok-secret"}, None, 5.0)
        self.assertIn("GET /v1/status: network error", str(ctx.exception))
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
        fake = self._redirect_fake(["https://other.invalid/v1/status"])
        with mock.patch.object(client_core, "requests", fake):
            code, _h, _b = client._http_send(
                "GET", "https://example.invalid/v1/status?agent=X",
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
                "GET", "https://example.invalid/v1/status",
                dict(self._SENSITIVE), None, 5.0)
        second = fake.request.call_args_list[1]
        self.assertIn("Authorization", second.kwargs["headers"])
        self.assertNotIn("X-Brain-Signature", second.kwargs["headers"])

    def test_network_error_hides_url_query_and_proxy(self):
        fake = self._fake_requests(
            exc="proxy http://user:pass@proxy.invalid:8080 failed for "
                "https://example.invalid/v1/status?agent=SecretAgent")
        with mock.patch.object(client_core, "requests", fake):
            with self.assertRaises(client.ClientError) as ctx:
                client._http_send(
                    "GET", "https://example.invalid/v1/status?agent=X",
                    {}, None, 5.0)
        msg = str(ctx.exception)
        self.assertIn("GET /v1/status: network error", msg)
        for leaked in ("proxy.invalid", "SecretAgent", "user:pass",
                       "example.invalid"):
            self.assertNotIn(leaked, msg)

    def test_urllib_fallback_when_requests_missing(self):
        with _Server() as srv, mock.patch.object(client_core, "requests", None):
            cfg = client.Config(
                agent="TestMuse", api_base=srv.base, token="tok-secret",
                home=Path(tempfile.mkdtemp()), timeout=5.0)
            status = {
                "schema": 1, "agent": "TestMuse",
                "reported_at": "2026-12-21T00:01:00Z",
                "desired_commit": "abc1234", "desired_source": "deploy",
                "conformance": "ok", "drifts": [],
                "measured": {"scripts": [], "core_files": [], "hooks": []},
            }
            result = client.report_status(cfg, status, dry_run=False)
            self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
