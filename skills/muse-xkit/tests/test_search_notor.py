#!/usr/bin/env python3
"""Offline tests: search legs degrade to direct when no Tor answers.

2026-12-14: DDG/Startpage/Tavily/You hard-routed via Tor; a machine
without Tor (and without local SearXNG) got 0 search results with no
hint. These tests pin the probe + direct fallback + missing-piece
notes + XKIT_SEARCH_DIRECT=0 fail-closed behaviour.
Run:  python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import importlib.util
import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "xkit.py")


def load_xkit():
    spec = importlib.util.spec_from_file_location("xkit_notor_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


x = load_xkit()
DEAD = "127.0.0.1:9"  # discard port: nothing answers


def reset_route_cache():
    x._TOR_ROUTE_CACHE.clear()
    x._TOR_ROUTE_NOTED.clear()
    x._SEARXNG_MISSING_NOTED = False


class TorRouteTest(unittest.TestCase):
    def setUp(self):
        reset_route_cache()

    def test_dead_tor_routes_direct_with_note_once(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(x._tor_route(DEAD), "")
            self.assertEqual(x._tor_route(DEAD), "")  # cached
        notes = [l for l in err.getvalue().splitlines() if "no SOCKS proxy" in l]
        self.assertEqual(len(notes), 1)
        self.assertIn("direct connection", notes[0])
        self.assertIn("XKIT_SEARCH_DIRECT=0", notes[0])

    def test_live_tor_route_kept(self):
        import socket
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        addr = f"127.0.0.1:{srv.getsockname()[1]}"
        try:
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(x._tor_route(addr), addr)
            self.assertEqual(err.getvalue(), "")
        finally:
            srv.close()

    def test_direct_forbidden_note(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"XKIT_SEARCH_DIRECT": "0"}), \
                redirect_stderr(err):
            self.assertEqual(x._tor_route(DEAD), "")
        self.assertIn("legs skipped", err.getvalue())

    def test_leg_label_marks_direct(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(x._leg_label("ddg", DEAD), "ddg(direct)")


class DirectFallbackTest(unittest.TestCase):
    def setUp(self):
        reset_route_cache()
        self.calls = []

        def fake_run(cmd, **kwargs):
            self.calls.append(cmd)
            return SimpleNamespace(
                returncode=0,
                stdout=b'<a class="result__a" href="https://x.com/a/status/123">t</a>\n200',
                stderr=b"")

        self.fake_run = fake_run

    def test_ddg_fetch_direct_has_no_proxy_but_keeps_guards(self):
        env = {"XKIT_DDG_TOR": DEAD}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(subprocess, "run", self.fake_run), \
                redirect_stderr(io.StringIO()):
            code, _ = x._ddg_fetch("https://html.duckduckgo.com/html/?q=test")
        self.assertEqual(code, 200)
        cmd = self.calls[-1]
        self.assertNotIn("--proxy", cmd)
        self.assertIn("--globoff", cmd)
        self.assertIn("--proto-redir", cmd)
        self.assertEqual(cmd[-2], "--")

    def test_ddg_direct_challenge_single_attempt(self):
        calls = []

        def challenged(cmd, **kwargs):
            calls.append(cmd)
            return SimpleNamespace(returncode=0,
                                   stdout=b"bots use DuckDuckGo\n202",
                                   stderr=b"")

        with mock.patch.dict(os.environ, {"XKIT_DDG_TOR": DEAD}), \
                mock.patch.object(subprocess, "run", challenged), \
                redirect_stderr(io.StringIO()):
            posts, status = x.search_ddg("bitcoin", 5)
        self.assertEqual((posts, status), ([], "202"))
        self.assertEqual(len(calls), 1)  # no circuit rotation direct

    def test_tavily_direct_429_single_attempt(self):
        calls = []

        def limited(cmd, **kwargs):
            calls.append(cmd)
            return SimpleNamespace(returncode=0, stdout=b"{}\n429", stderr=b"")

        with mock.patch.dict(os.environ, {"XKIT_DDG_TOR": DEAD}), \
                mock.patch.object(subprocess, "run", limited), \
                redirect_stderr(io.StringIO()):
            posts, status = x.search_tavily("bitcoin", 5)
        self.assertEqual((posts, status), ([], "429"))
        self.assertEqual(len(calls), 1)
        self.assertNotIn("--proxy", calls[0])

    def test_you_direct_single_attempt(self):
        calls = []

        def down(cmd, **kwargs):
            calls.append(cmd)
            return SimpleNamespace(returncode=0, stdout=b"\n0", stderr=b"")

        with mock.patch.dict(os.environ, {"XKIT_DDG_TOR": DEAD}), \
                mock.patch.object(subprocess, "run", down), \
                redirect_stderr(io.StringIO()):
            posts, status = x.search_you("bitcoin", 5)
        self.assertEqual((posts, status), ([], "fail"))
        self.assertEqual(len(calls), 1)

    def test_direct_forbidden_skips_without_curl(self):
        env = {"XKIT_DDG_TOR": DEAD, "XKIT_SEARCH_DIRECT": "0"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(subprocess, "run", self.fake_run), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(x._ddg_fetch("https://html.duckduckgo.com/"), (0, ""))
            self.assertEqual(
                x._tor_curl_post("https://api.tavily.com/search", {}, []), (0, ""))
        self.assertEqual(self.calls, [])


class SearxngMissingNoteTest(unittest.TestCase):
    def setUp(self):
        reset_route_cache()

    def test_missing_searxng_notes_once(self):
        err = io.StringIO()
        with mock.patch.object(x, "_searxng_base", return_value=""), \
                redirect_stderr(err):
            self.assertEqual(x.search_searxng("bitcoin", 5), [])
            self.assertEqual(x.search_searxng("bitcoin", 5), [])
        notes = [l for l in err.getvalue().splitlines() if "searxng:" in l]
        self.assertEqual(len(notes), 1)
        self.assertIn("XKIT_SEARXNG_URL", notes[0])


if __name__ == "__main__":
    unittest.main()
