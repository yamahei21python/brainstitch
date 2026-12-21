"""Regression tests for the 2026-12-14 scrape pagination gap.

Old behaviour lost posts three ways (offline-reproduced before fix):
1. a salvaged (truncated/malformed) page that still carried a cursor
   advanced pagination past the unreceived tail of that page;
2. a transient non-200 empty page parsed as end-of-timeline;
3. a page whose items were all reply-filtered/duplicates ended the
   walk even though the cursor was still advancing.
Network is mocked at _fx_statuses_page / http_get; sleeps are stubbed.
"""
import importlib.util, unittest, urllib.error
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("xkit", "scripts/xkit.py")
xkit = importlib.util.module_from_spec(spec); spec.loader.exec_module(xkit)


def post(pid, reply=None):
    return {"type": "status", "id": str(pid), "text": f"p{pid}",
            "author": {"screen_name": "alice"},
            "replying_to": {"screen_name": reply} if reply else None,
            "created_at": "Sun Dec 06 08:02:59 +0000 2026"}


class ScrapeGap(unittest.TestCase):
    def run_scrape(self, pages, count=10, include_replies=False):
        calls = []

        def fake_page(url):
            calls.append(url)
            if not pages:
                raise AssertionError(f"unexpected extra fetch: {url}")
            item = pages.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        meta = {}
        with patch.object(xkit, "_fx_statuses_page", fake_page), \
             patch.object(xkit.time, "sleep", lambda *_: None):
            posts = xkit.scrape_fxembed("alice", count, include_replies,
                                        meta=meta)
        return [p["id"] for p in posts], meta, calls

    def test_salvaged_page_cursor_not_trusted(self):
        # Salvaged page holds 1,2 and a cursor past 3,4; the clean
        # refetch of the same page yields 1,2,3 and a safe cursor.
        ids, meta, calls = self.run_scrape([
            ([post(1), post(2)], "CUR_PAST_4", True),
            ([post(1), post(2), post(3)], "CUR3", False),
            ([post(4), post(5)], None, False),
        ])
        self.assertEqual(ids, ["1", "2", "3", "4", "5"])
        self.assertEqual(meta["ended"], "cursor_exhausted")
        # Refetch must reuse the original page (no cursor), never the
        # salvaged cursor.
        self.assertNotIn("CUR_PAST_4", calls[1])

    def test_salvage_unrecovered_stops_instead_of_jumping(self):
        err = OSError("boom")
        ids, meta, calls = self.run_scrape([
            ([post(1), post(2)], "CUR_PAST_4", True),
            err, err, err, err,
        ])
        self.assertEqual(ids, ["1", "2"])
        self.assertEqual(meta["ended"], "salvage_unrecovered")
        self.assertTrue(all("CUR_PAST_4" not in c for c in calls))

    def test_salvaged_items_merged_with_clean_refetch(self):
        # Clean refetch is a smaller page (1,2); salvaged extra 3 is
        # kept and deduped when the next page refetches it.
        ids, meta, _ = self.run_scrape([
            ([post(1), post(2), post(3)], None, True),
            ([post(1), post(2)], "CUR2", False),
            ([post(3), post(4)], None, False),
        ])
        self.assertEqual(ids, ["1", "2", "3", "4"])

    def test_transient_empty_page_retried(self):
        ids, meta, _ = self.run_scrape([
            ([post(1), post(2)], "CUR2", False),
            ([], None, False),
            ([post(3), post(4)], None, False),
        ])
        self.assertEqual(ids, ["1", "2", "3", "4"])

    def test_filtered_only_page_does_not_end_walk(self):
        ids, meta, _ = self.run_scrape([
            ([post(1)], "CUR2", False),
            ([post(2, reply="bob"), post(3, reply="carol")], "CUR3", False),
            ([post(4)], None, False),
        ])
        self.assertEqual(ids, ["1", "4"])
        self.assertEqual(meta["ended"], "cursor_exhausted")

    def test_no_new_pages_streak_caps_walk(self):
        ids, meta, _ = self.run_scrape([
            ([post(1)], "CUR2", False),
            ([post(1)], "CUR3", False),
            ([post(1)], "CUR4", False),
            ([post(1)], "CUR5", False),
        ])
        self.assertEqual(ids, ["1"])
        self.assertEqual(meta["ended"], "no_new_pages")

    def test_fx_page_non200_raises(self):
        with patch.object(xkit, "http_get", return_value=(
                404, b'{"code":404,"results":[],"cursor":'
                     b'{"top":null,"bottom":null}}')):
            with self.assertRaises(urllib.error.HTTPError):
                xkit._fx_statuses_page("https://api.fxtwitter.com/2/x")

    def test_fx_page_body_code_non200_raises(self):
        with patch.object(xkit, "http_get", return_value=(
                200, b'{"code":404,"results":[]}')):
            with self.assertRaises(urllib.error.HTTPError):
                xkit._fx_statuses_page("https://api.fxtwitter.com/2/x")

    def test_note_labels_early_pagination_end(self):
        note, _ = xkit._scrape_note("alice", 500, [post(1)], False,
                                    meta={"ended": "salvage_unrecovered"})
        self.assertIn("pagination ended early (salvage_unrecovered)", note)
        note, _ = xkit._scrape_note("alice", 1, [post(1)], False,
                                    meta={"ended": "count_reached"})
        self.assertNotIn("ended early", note)


if __name__ == "__main__":
    unittest.main()


def ts_post(pid, ts, reply=None, author="alice"):
    p = post(pid, reply=reply)
    p["author"] = {"screen_name": author}
    p["created_timestamp"] = ts
    return p


class MediaMerge(unittest.TestCase):
    def run_merge(self, statuses_pages, media_pages, count=3):
        def fake_page(url):
            pages = media_pages if "/media?" in url else statuses_pages
            if not pages:
                raise AssertionError(f"unexpected extra fetch: {url}")
            item = pages.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        meta = {}
        with patch.object(xkit, "_fx_statuses_page", fake_page), \
             patch.object(xkit.time, "sleep", lambda *_: None):
            posts = xkit.scrape_fxembed("alice", count, False, meta=meta,
                                        media_merge=True)
        return [p["id"] for p in posts], meta

    def test_media_merge_fills_module_order_hole(self):
        # Timeline fills count=3 with a resurfaced old post (id 1,
        # ts 100) while the Dec-6-style media post (id 9, ts 250)
        # sits past the cut; media merge recovers it on top of the
        # requested count, output chronological.
        ids, meta = self.run_merge(
            [([ts_post(3, 300), ts_post(2, 200), ts_post(1, 100)],
              "CUR", False)],
            [([ts_post(9, 250), ts_post(2, 200)], None, False)],
            count=3)
        self.assertEqual(ids, ["3", "9", "2", "1"])
        self.assertEqual(meta["media_recovered"], 1)

    def test_media_leg_failure_does_not_fail_scrape(self):
        ids, meta = self.run_merge(
            [([ts_post(3, 300), ts_post(2, 200)], None, False)],
            [OSError("down"), OSError("down"), OSError("down")],
            count=5)
        self.assertEqual(ids, ["3", "2"])
        self.assertEqual(meta["media_recovered"], 0)

    def test_media_extras_respect_filters_and_range(self):
        ids, meta = self.run_merge(
            [([ts_post(3, 300), ts_post(2, 200)], None, False)],
            [([ts_post(8, 250, reply="bob"),          # reply to other
               ts_post(7, 150, author="bob"),          # not authored
               ts_post(6, 50),                         # older than range
               ts_post(9, 260)], None, False)],
            count=5)
        self.assertEqual(ids, ["3", "9", "2"])
        self.assertEqual(meta["media_recovered"], 1)
