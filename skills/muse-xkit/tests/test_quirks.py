import importlib.util, io, json, sys, unittest
from contextlib import redirect_stdout, redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("xkit", "scripts/xkit.py")
xkit = importlib.util.module_from_spec(spec); spec.loader.exec_module(xkit)

def post(author, pid="1234567890"):
    return {"id": pid, "text": "hi", "author": {"screen_name": author},
            "likes": 0, "reposts": 0, "replies": 0, "bookmarks": 0,
            "created_at": "Sat Dec 12 00:00:00 +0000 2026"}

class Quirks(unittest.TestCase):
    def test_reposts_marked(self):
        out = xkit._annotate_scrape([post("alice"), post("bob")], "alice")
        self.assertTrue(out[0]["_xkit"]["authored_by_requested"])
        self.assertTrue(out[1]["_xkit"]["is_repost"])
        self.assertEqual(out[1]["_xkit"]["reposted_by"], "alice")

    def test_scrape_json_parses_cleanly(self):
        args = SimpleNamespace(handle="alice", count=2, include_replies=False, json=True)
        buf, err = io.StringIO(), io.StringIO()
        with patch.object(xkit, "scrape_fxembed", return_value=[post("alice"), post("bob")]):
            with redirect_stdout(buf), redirect_stderr(err):
                xkit.cmd_scrape(args)
        d = json.loads(buf.getvalue())  # raises if trailing non-JSON
        self.assertEqual(d["counts"], {"shown": 2, "authored": 1, "reposts": 1})
        self.assertIn("channel=", err.getvalue())

    def test_scrape_text_marks_repost_and_counts(self):
        args = SimpleNamespace(handle="alice", count=2, include_replies=False, json=False)
        buf = io.StringIO()
        with patch.object(xkit, "scrape_fxembed", return_value=[post("alice"), post("bob")]):
            with redirect_stdout(buf):
                xkit.cmd_scrape(args)
        self.assertIn("(1 authored, 1 reposts)", buf.getvalue())
        self.assertIn("[repost by @alice]", buf.getvalue())

    def test_zero_comments_is_success(self):
        args = SimpleNamespace(url="https://x.com/alice/status/1234567890", count=5, pages=1)
        buf = io.StringIO()
        with patch.object(xkit, "http_json", return_value={"status": post("alice"), "thread": [], "replies": [], "cursor": {}}):
            with redirect_stdout(buf):
                xkit.cmd_comments(args)  # must not SystemExit
        self.assertIn("(no comments)", buf.getvalue())

    def test_hot_count_matches_shown(self):
        args = SimpleNamespace(platform="weibo", count=2)
        items = [{"title": f"t{i}", "url": "https://example.com"} for i in range(30)]
        buf = io.StringIO()
        with patch.object(xkit, "http_json", return_value={"items": items}):
            with redirect_stdout(buf):
                xkit.cmd_hot(args)
        self.assertIn("showing 2 of 30", buf.getvalue())

    def test_zero_count_rejected(self):
        with self.assertRaises(SystemExit) as cm:
            xkit._validate_positive("count", 0)
        self.assertEqual(cm.exception.code, 2)

    def test_invalid_region_rejected(self):
        args = SimpleNamespace(region="not-a-real-region-xyz", count=5, state=None)
        with patch.object(xkit, "_trends24", return_value=[]), \
             patch.object(xkit, "_getdaytrends", return_value=[]):
            with self.assertRaises(SystemExit) as cm:
                with redirect_stderr(io.StringIO()):
                    xkit.cmd_trends(args)
        self.assertEqual(cm.exception.code, 2)

if __name__ == "__main__":
    unittest.main()
