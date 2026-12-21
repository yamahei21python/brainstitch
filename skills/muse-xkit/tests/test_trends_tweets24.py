import importlib.util, io, time, unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("xkit", "scripts/xkit.py")
xkit = importlib.util.module_from_spec(spec); spec.loader.exec_module(xkit)

def board(age_hours=0.5):
    ts = (datetime.now(timezone.utc) - timedelta(hours=age_hours)).isoformat()
    return f'''<time datetime="{ts}">x</time>
    <a class="trend-card"><div class="trend-rank">1</div>
      <div class="trend-info"><strong>#Alpha</strong></div></a>
    <a class="trend-card"><div class="trend-rank">2</div>
      <div class="trend-info"><strong>Beta</strong> <span>· 25K tweets</span></div></a>
    <a class="trend-card"><div class="trend-rank">3</div>
      <div class="trend-info"><strong>Beta</strong></div></a>'''

class Tweets24(unittest.TestCase):
    def test_parse_dedupe_and_approx_volume(self):
        items = xkit._parse_tweets24(board(), 10)
        self.assertEqual([i["name"] for i in items], ["#Alpha", "Beta"])
        self.assertEqual(items[1]["volume"], 25000)
        self.assertTrue(items[1]["approx"])

    def test_stale_snapshot_rejected(self):
        with self.assertRaises(RuntimeError):
            xkit._parse_tweets24(board(age_hours=6), 10)

    def test_worldwide_falls_back_to_tweets24(self):
        args = SimpleNamespace(region="", count=2, state="/tmp/xkit-test-state.json")
        buf = io.StringIO()
        tw = [{"name": "A", "context": "", "volume": None, "approx": True},
              {"name": "B", "context": "", "volume": 1000, "approx": True}]
        with patch.object(xkit, "_trends24", return_value=[]), \
             patch.object(xkit, "_tweets24", return_value=tw):
            with redirect_stdout(buf), redirect_stderr(io.StringIO()):
                xkit.cmd_trends(args)
        self.assertIn("via tweets24:worldwide", buf.getvalue())

if __name__ == "__main__":
    unittest.main()
