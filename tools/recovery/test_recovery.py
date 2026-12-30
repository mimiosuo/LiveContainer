"""Offline regression tests. No accounts, network endpoints or personal files."""
import contextlib
import io
import json
from pathlib import Path
import plistlib
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import archive
import watch

PATCHER = Path(__file__).resolve().parents[2] / ".github/sidepatch.py"


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.root = self.tmp / "store"
        self.root.mkdir()


class ArchiveTest(Sandbox):
    def ipa(self, revision="a"*40, bundle="com.kdt.livecontainer"):
        path = self.tmp / "LiveContainer-ios-gh123.ipa"
        with zipfile.ZipFile(path, "w") as z:
            for folder, identifier, binary in [(archive.APP, bundle, "LiveContainer"),
                    (archive.EMBED, "com.SideStore.SideStore", "SideStore")]:
                info = {"CFBundleIdentifier": identifier, "CFBundleExecutable": binary,
                        "CFBundleVersion": "3.8.30", "LCSourceCommit": revision}
                z.writestr(folder + "Info.plist", plistlib.dumps(info))
                z.writestr(folder + binary, b"simulated")
        return path

    def test_confirm_then_restore(self):
        path = self.ipa()
        record = archive.keep(self.root, path)
        sha = record["sha256"]
        self.assertEqual(archive.keep(self.root, path), record)
        output = self.tmp / "rollback.ipa"
        with self.assertRaises(ValueError):
            archive.restore(self.root, sha, output)
        with self.assertRaises(ValueError):
            archive.confirm(self.root, sha, "b"*40)
        archive.confirm(self.root, sha, record["commit"])
        archive.restore(self.root, sha, output)
        self.assertEqual(output.read_bytes(), path.read_bytes())
        with self.assertRaises(FileExistsError):
            archive.restore(self.root, sha, output)
        with (self.root / sha / "app.ipa").open("ab") as f:
            f.write(b"changed")
        with self.assertRaises(ValueError):
            archive.restore(self.root, sha, self.tmp / "bad.ipa")

    def test_scan_skips_invalid_files(self):
        for path in [self.ipa(revision="wrong")]:
            with self.assertRaises(ValueError):
                archive.keep(self.root, path)
        with self.assertRaises(ValueError):
            archive.keep(self.root, self.ipa(bundle="other"))
        path = self.ipa()
        (self.tmp / "LiveContainer-ios-gh7.ipa").write_bytes(b"partial")
        (self.tmp / "LiveContainer-ios-gh8.ipa").symlink_to(path)
        with contextlib.redirect_stdout(io.StringIO()):
            archive.scan(self.root, self.tmp)
            archive.scan(self.root, self.tmp)
        self.assertEqual(len(list(self.root.iterdir())), 1)
        self.assertFalse((self.root / archive.digest(path) / "device-tested").exists())

    def test_receipt_mismatch(self):
        rec = archive.keep(self.root, self.ipa())
        folder = self.root / rec["sha256"]
        (folder / "record.json").write_text("{}")
        with self.assertRaises(ValueError):
            archive.verify(self.root, rec["sha256"])
        with self.assertRaises(ValueError):
            archive.entry(self.root, "../invalid")


class WatchTest(Sandbox):
    def test_outage_and_recovery(self):
        snapshot = {"BackendState": "Running", "Self": {"Online": True}, "Peer": {
            name: {"Online": True, "TailscaleIPs": [name]} for name in ["host", "relay"]}}
        def check():
            return watch.peers(snapshot, "host", "relay", lambda _: True)
        start = watch.transition({}, check(), 1)
        snapshot["Peer"]["relay"]["Online"] = False
        self.assertEqual(check(), "reflector offline")
        snapshot["Peer"]["host"]["Online"] = False
        self.assertEqual(check(), "host and reflector offline")
        one = watch.transition(start, check(), 2)
        two = watch.transition(one, check(), 3)
        self.assertEqual((one["state"], two["state"], two["last_ok"]), ("checking", "alert", 1))
        self.assertEqual(watch.transition(two, start["detail"], 4)["state"], "healthy")
        snapshot["Self"]["Online"] = False
        self.assertEqual(check(), "observer unavailable")

    def test_remote_units_and_monitor(self):
        response = subprocess.CompletedProcess([], 0, stdout=b"active\nactive\nactive\nactive\n")
        with patch.object(watch.subprocess, "run", return_value=response):
            self.assertEqual(watch.services("fixture", "example"), "peers reachable")
            response.stdout = b"inactive\nactive\nactive\nactive\n"
            self.assertIn("reflector.service inactive", watch.services("fixture", "example"))
            response.returncode = 255
            self.assertIn("unavailable", watch.services("fixture", "example"))
        with patch.object(watch.subprocess, "check_output", return_value=b"{}"), \
                patch.object(watch, "peers", return_value="peers reachable"), \
                patch.object(watch, "services", return_value="service inactive"), \
                contextlib.redirect_stdout(io.StringIO()):
            state = self.tmp / "status.json"
            self.assertEqual(watch.monitor(state, "host", "relay"), 0)
            self.assertEqual(watch.monitor(state, "host", "relay"), 1)

    def test_upstream_content_is_data(self):
        repo = watch.REPOS[0]
        rows = watch.normalize(repo, "issues", [
            {"number": 7, "title": "Fix 503 \x1b[0m\n\u202e sign-in",
             "updated_at": "2026-01-01", "state": "closed", "pull_request": {"merged_at": "date"},
             "html_url": "https://example.invalid", "body": "private-marker"}])
        self.assertEqual(rows[0]["url"], "https://github.com/" + repo + "/pull/7")
        self.assertEqual(rows[0]["status"], "merged")
        self.assertNotIn("private-marker", json.dumps(rows))
        self.assertNotIn("\x1b", rows[0]["title"])
        self.assertIn("sign-in", rows[0]["topics"])
        self.assertEqual(watch.normalize(repo, "commits", [{"sha": "a"*40, "commit": {
            "message": "Fix certificate selection", "committer": {"date": "2026-01-02"}}}])[0]["topics"], ["signing"])
        self.assertEqual(watch.normalize(repo, "releases", [
            {"name": "v1", "id": 5, "published_at": "2026-01-01"}])[0]["status"], "released")

    def test_feed_failures_keep_previous_results(self):
        path = self.root / "upstream.json"
        def fail(repo, feed):
            raise OSError("offline")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(watch.update(path, lambda r, f: [{"id": "1", "updated": "now", "kind": f,
                "url": "https://example.invalid", "status": "open", "topics": [], "title": "safe"}]), 0)
            self.assertEqual(watch.update(path, fail), 1)
            self.assertEqual(watch.report(self.root), 1)
        feeds = watch.load(path)["feeds"]
        self.assertEqual(len(feeds), 12)
        self.assertTrue(all(f["items"] and f["error"] == "OSError" for f in feeds.values()))


class SeriesTest(Sandbox):
    def test_order_and_isolation(self):
        helper = runpy.run_path(str(PATCHER))
        git = helper["git"]
        git(self.root, "init", "-q")
        path = self.root / "file.swift"
        path.write_text("before\n")
        git(self.root, "add", "file.swift")
        git(self.root, "-c", "user.name=Tests", "-c", "user.email=tests@local.invalid",
            "commit", "-qm", "test fixture")
        def change(a, b):
            return f"--- a/file.swift\n+++ b/file.swift\n@@ -1 +1 @@\n-{a}\n+{b}\n".encode()
        stack = [(self.root, "first", change("before", "after")), (self.root, "next", change("after", "final"))]
        with patch.dict(helper["TARGETS"], {"sample": self.root}, clear=True):
            tree = helper["preflight"](stack)
            self.assertEqual(path.read_text(), "before\n")
            self.assertEqual(git(self.root, "status", "--porcelain"), b"")
            run = subprocess.run
            def quiet(*args, **kwargs):
                return run(*args, stderr=subprocess.PIPE, **kwargs)
            with self.assertRaisesRegex(SystemExit, "Cannot apply next"), patch.object(subprocess, "run", quiet):
                helper["preflight"](stack[::-1])
            path.write_text("keep\n")
            with self.assertRaises(SystemExit):
                helper["prepare"](stack, tree)
            self.assertEqual(path.read_text(), "keep\n")
            path.write_text("before\n")
            helper["prepare"](stack, tree)
            self.assertEqual(path.read_text(), "final\n")

    def test_inventory(self):
        helper = runpy.run_path(str(PATCHER))
        self.assertTrue(helper["series"]())
        for name in ["../bad.patch", "sidestore-a/../b.patch", "other-a.patch"]:
            with self.assertRaises(SystemExit):
                helper["target"](name)


if __name__ == "__main__":
    unittest.main()
