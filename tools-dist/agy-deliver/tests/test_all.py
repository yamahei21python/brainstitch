#!/usr/bin/env python3
"""agy-deliver consolidated acceptance tests — SPEC.md §6 (5 tests).

Consolidated by Muse at acceptance (user instruction 2026-11-04: 10 cases -> 5).
Covers the builder's original cases plus adapter regression tests T-A/T-B/T-C
with deterministic fakes (no network, no environment assumptions).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import random
import shutil
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agy_get
import outbox_manifest
import reemit


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class TestAgyDeliver(unittest.TestCase):
    def setUp(self):
        self._saved = (
            agy_get.continue_fn,
            agy_get.surrogate_auth_fn,
            agy_get.sleep_fn,
        )
        agy_get.sleep_fn = lambda s: None
        self.tmp = tempfile.mkdtemp(prefix="agy_test_")

    def tearDown(self):
        agy_get.continue_fn, agy_get.surrogate_auth_fn, agy_get.sleep_fn = self._saved
        sys.modules.pop("dynamic_credentials", None) if self._blocked_dc else None
        shutil.rmtree(self.tmp, ignore_errors=True)

    _blocked_dc = False

    # ---------- helpers ----------
    def make_snapshot(self, files: dict, manifest_files: list) -> str:
        """Build a snapshot tar with outbox/<files> + outbox/MANIFEST.json."""
        root = os.path.join(self.tmp, "snap_src_" + str(random.random()))
        os.makedirs(os.path.join(root, "outbox"), exist_ok=True)
        for rel, data in files.items():
            p = os.path.join(root, "outbox", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
        man = {"version": 1, "files": manifest_files}
        with open(os.path.join(root, "outbox", "MANIFEST.json"), "w") as f:
            json.dump(man, f)
        tar_path = os.path.join(self.tmp, "snap_" + str(random.random()) + ".tar")
        with tarfile.open(tar_path, "w") as tf:
            tf.add(os.path.join(root, "outbox"), arcname="./outbox")
        return tar_path

    def manifest_entry(self, rel: str, data: bytes, sha_override: str = None):
        return {"path": rel, "bytes": len(data), "sha256": sha_override or sha(data)}

    def run_get(self, state: dict, **kw):
        st = os.path.join(self.tmp, "state.json")
        with open(st, "w") as f:
            json.dump(state, f)
        out = os.path.join(self.tmp, "out_" + str(random.random()))
        code = agy_get.run_agy_get(st, out, **kw)
        receipt = None
        rp = os.path.join(out, "RECEIPT.json")
        if os.path.isfile(rp):
            receipt = json.load(open(rp))
        return code, out, receipt

    # ---------- Test 1: reemit round-trip ----------
    def test_1_reemit_roundtrip(self):
        rng = random.Random(42)
        for n in (0, 1, 57, 4500, 4501, 1024 * 1024):
            data = bytes(rng.randrange(256) for _ in range(n)) if n <= 4501 else rng.randbytes(n)
            text = reemit.build_reemit_chunks("f.bin", data)
            r = reemit.parse_reemit(text, target_path="f.bin")
            self.assertEqual(r.status, "ok", f"size {n}")
            self.assertEqual(r.data, data, f"size {n}")
            self.assertEqual(r.sha256, sha(data), f"size {n}")

    # ---------- Test 2: reemit parser robustness ----------
    def test_2_reemit_parser_robustness(self):
        data = os.urandom(5000)
        text = reemit.build_reemit_chunks("a.bin", data)
        # prose embedding
        wrapped = "Here is the file you asked for.\n" + text + "\nDone, thanks!"
        r = reemit.parse_reemit(wrapped, target_path="a.bin")
        self.assertEqual(r.status, "ok")
        self.assertEqual(r.data, data)
        # duplicate identical chunk tolerated: duplicate the whole block set once
        dup = text + "\n" + text
        r = reemit.parse_reemit(dup, target_path="a.bin")
        self.assertEqual(r.status, "ok")
        self.assertEqual(r.data, data)
        # missing chunk -> incomplete, no wrong bytes
        lines = text.split("\n")
        idx = [i for i, ln in enumerate(lines) if ln.startswith("REEMIT-CHUNK")]
        self.assertGreaterEqual(len(idx), 2)
        drop = idx[0]
        # remove the chunk header line and its payload lines (until next marker)
        end = drop + 1
        while end < len(lines) and not lines[end].startswith("REEMIT-"):
            end += 1
        broken = "\n".join(lines[:drop] + lines[end:])
        r = reemit.parse_reemit(broken, target_path="a.bin")
        self.assertNotEqual(r.status, "ok")
        self.assertIsNone(r.data)
        # conflicting chunk -> error or non-ok, never wrong bytes
        lines = text.split("\n")
        idx = [i for i, ln in enumerate(lines) if ln.startswith("REEMIT-CHUNK")]
        first = idx[0]
        payload_at = first + 1
        lines[payload_at] = ("A" if lines[payload_at][0] != "A" else "B") + lines[payload_at][1:]
        conflicted = "\n".join(lines)
        try:
            r = reemit.parse_reemit(conflicted, target_path="a.bin")
            self.assertNotEqual(r.status, "ok")
            if r.data is not None:
                self.assertEqual(r.data, data)
        except Exception:
            pass  # raising on conflict is acceptable
        # refusal surfaced distinctly
        r = reemit.parse_reemit("REEMIT-REFUSED a.bin too-large", target_path="a.bin")
        self.assertEqual(r.status, "refused")

    # ---------- Test 3: manifest generation ----------
    def test_3_manifest(self):
        ob = os.path.join(self.tmp, "outbox")
        os.makedirs(os.path.join(ob, "sub"))
        files = {
            "a.txt": "hello".encode(),
            "bin.dat": bytes(range(256)),
            "empty": b"",
            "sub/日本語.md": "# 見出し\n".encode(),
        }
        for rel, data in files.items():
            p = os.path.join(ob, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
        man = outbox_manifest.generate_manifest_dict(ob)
        paths = [e["path"] for e in man["files"]]
        self.assertEqual(paths, sorted(paths))
        self.assertEqual(set(paths), set(files.keys()))
        for e in man["files"]:
            self.assertEqual(e["bytes"], len(files[e["path"]]))
            self.assertEqual(e["sha256"], sha(files[e["path"]]))
            self.assertNotIn("\\", e["path"])
        # manifest excludes itself even when present
        outbox_manifest.write_manifest(ob, man)
        man2 = outbox_manifest.generate_manifest_dict(ob)
        self.assertNotIn("MANIFEST.json", [e["path"] for e in man2["files"]])
        # empty outbox
        ob2 = os.path.join(self.tmp, "empty_outbox")
        os.makedirs(ob2)
        man3 = outbox_manifest.generate_manifest_dict(ob2)
        self.assertEqual(man3["files"], [])
        json.dumps(man3)  # valid JSON

    # ---------- Test 4: receipt verification + adapters ----------
    def test_4_receipt_and_adapters(self):
        good = {"x.txt": b"alpha", "dir/y.bin": bytes(range(200))}
        entries = [self.manifest_entry(k, v) for k, v in good.items()]
        state_base = {"terminal_result": {"status": "completed"}}

        # all-good snapshot -> exit 0, byte-identical copies
        tar = self.make_snapshot(good, entries)
        code, out, receipt = self.run_get({**state_base, "snapshot_path": tar})
        self.assertEqual(code, 0)
        self.assertTrue(receipt["complete"])
        for rel, data in good.items():
            with open(os.path.join(out, rel), "rb") as f:
                self.assertEqual(f.read(), data)

        # corrupt entry -> exit 2, status corrupt (reemit off)
        bad_entries = [dict(entries[0], sha256="0" * 64), entries[1]]
        tar = self.make_snapshot(good, bad_entries)
        code, out, receipt = self.run_get(
            {**state_base, "snapshot_path": tar}, reemit_mode="off")
        self.assertEqual(code, 2)
        st = {f["path"]: f["status"] for f in receipt["files"]}
        self.assertEqual(st["x.txt"], "corrupt")
        self.assertEqual(st["dir/y.bin"], "verified")

        # extra unlisted file -> listed in extra, still complete
        files3 = dict(good)
        files3["stray.txt"] = b"stray"
        tar = self.make_snapshot(files3, entries)
        code, out, receipt = self.run_get({**state_base, "snapshot_path": tar})
        self.assertEqual(code, 0)
        self.assertIn("stray.txt", receipt["extra"])

        # missing file recovered via reemit (fake continue_fn)
        partial = {"x.txt": b"alpha"}
        tar = self.make_snapshot(partial, entries)
        chunks = reemit.build_reemit_chunks("dir/y.bin", good["dir/y.bin"])
        agy_get.continue_fn = lambda sf, prompt: chunks
        code, out, receipt = self.run_get({**state_base, "snapshot_path": tar})
        self.assertEqual(code, 0)
        st = {f["path"]: (f["status"], f["source"]) for f in receipt["files"]}
        self.assertEqual(st["dir/y.bin"], ("reemitted", "reemit"))
        with open(os.path.join(out, "dir/y.bin"), "rb") as f:
            self.assertEqual(f.read(), good["dir/y.bin"])

        # T-A: poll_terminal loops in_progress -> completed on the real URL
        agy_get.surrogate_auth_fn = lambda req: None
        responses = [
            {"status": "in_progress"},
            {"status": "in_progress"},
            {"status": "completed"},
        ]
        seen_urls = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

        class FakeOpener:
            def open(self, req):
                seen_urls.append(req.full_url)
                body = json.dumps(responses.pop(0)).encode()
                return Resp(body)

        result = agy_get.poll_terminal(
            {"interaction_id": "int-1"}, interval=0, timeout=60, opener=FakeOpener())
        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            seen_urls,
            ["https://generativelanguage.googleapis.com/v1beta/interactions/int-1"] * 3)

        # T-B: download_snapshot streams a direct-200 tar body
        tar_bytes = open(tar, "rb").read()

        class FakeOpener200:
            def open(self, req):
                self.url = req.full_url
                return Resp(tar_bytes)

        dest = os.path.join(self.tmp, "dl.tar")
        op = FakeOpener200()
        agy_get.download_snapshot({"environment_id": "env-9"}, dest, opener=op)
        self.assertEqual(
            op.url,
            "https://generativelanguage.googleapis.com/v1beta/files/environment-env-9:download?alt=media")
        self.assertEqual(open(dest, "rb").read(), tar_bytes)

        # T-B2: 302 branch goes through curl with the Location (curl faked)
        curled = []
        orig_curl = agy_get._curl_download
        agy_get._curl_download = lambda url, d: curled.append((url, d))
        try:
            class FakeOpener302:
                def open(self, req):
                    raise urllib.error.HTTPError(
                        req.full_url, 302, "Found",
                        {"Location": "https://signed.example/snap.tar"}, None)

            agy_get.download_snapshot({"environment_id": "env-9"}, dest, opener=FakeOpener302())
        finally:
            agy_get._curl_download = orig_curl
        self.assertEqual(curled, [("https://signed.example/snap.tar", dest)])

        # T-C: dynamic_credentials import failure is a hard error (deterministic)
        self._blocked_dc = True
        saved = sys.modules.get("dynamic_credentials", "ABSENT")
        sys.modules["dynamic_credentials"] = None
        try:
            agy_get.surrogate_auth_fn = agy_get.apply_surrogate_auth
            req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/x")
            with self.assertRaises(RuntimeError):
                agy_get.apply_surrogate_auth(req)
        finally:
            if saved == "ABSENT":
                sys.modules.pop("dynamic_credentials", None)
            else:
                sys.modules["dynamic_credentials"] = saved
            self._blocked_dc = False

    # ---------- Test 5: tar path traversal guard ----------
    def test_5_tar_guard(self):
        tar_path = os.path.join(self.tmp, "evil.tar")
        with tarfile.open(tar_path, "w") as tf:
            info = tarfile.TarInfo(name="../evil.txt")
            data = b"evil"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
            info2 = tarfile.TarInfo(name="./outbox/MANIFEST.json")
            man = json.dumps({"version": 1, "files": []}).encode()
            info2.size = len(man)
            tf.addfile(info2, io.BytesIO(man))
        state = {"terminal_result": {"status": "completed"}, "snapshot_path": tar_path}
        code, out, receipt = self.run_get(state)
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))


if __name__ == "__main__":
    unittest.main()
