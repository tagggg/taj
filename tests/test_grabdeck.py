"""Run with: python -m unittest discover tests"""
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from grabdeck import engine, net, organizer, server, updates

DATA = os.urandom(6 * 1024 * 1024 + 123)


class Site(BaseHTTPRequestHandler):
    etag = '"v1"'
    data = DATA
    delay = 0
    drops = 0
    ranges = []
    cookies = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        cls = type(self)
        cls.cookies[self.path] = self.headers.get("Cookie")
        if self.path == "/page":
            body = b'<a href="a%20b.pdf">Report</a><a href="/about">x</a><a download href="/get?id=1">G</a><img src="p.png">'
            return self.reply(200, body, {"Content-Type": "text/html"})
        if self.path == "/away":
            port = self.server.server_port
            return self.reply(302, b"", {"Location": f"http://localhost:{port}/landed.bin"})
        if self.path == "/missing.zip":
            return self.reply(404, b"")
        if self.path == "/empty.txt":
            return self.reply(200, b"")
        headers = {"ETag": cls.etag}
        if self.path.startswith("/named"):
            headers["Content-Disposition"] = "attachment; filename*=UTF-8''..%2F..%2Fr%C3%A9sum%C3%A9.pdf"
        asked = re.match(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
        if self.path.startswith("/plain") or not asked or self.headers.get("If-Range", cls.etag) != cls.etag:
            return self.reply(200, cls.data, headers)
        start, end = int(asked[1]), int(asked[2])
        cls.ranges.append((start, end))
        headers["Content-Range"] = f"bytes {start}-{end}/{len(cls.data)}"
        self.reply(206, cls.data[start:end + 1], headers)

    def reply(self, status, body, headers=None):
        cls = type(self)
        self.send_response(status)
        for key, value in {"Content-Length": len(body), **(headers or {})}.items():
            self.send_header(key, str(value))
        self.end_headers()
        if len(body) > 1000 and cls.drops > 0:
            cls.drops -= 1
            try:
                self.wfile.write(body[:len(body) // 2])
            except OSError:
                pass
            self.close_connection = True
            return
        try:
            for at in range(0, len(body), 65536):
                self.wfile.write(body[at:at + 65536])
                time.sleep(cls.delay)
        except OSError:
            pass


class Case(unittest.TestCase):
    def setUp(self):
        Site.etag, Site.data, Site.delay, Site.drops, Site.ranges, Site.cookies = '"v1"', DATA, 0, 0, [], {}
        self.site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.site.daemon_threads = True
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.site.server_port}"
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.manager = self.open_manager()
        self.manager.update_settings({"folder": str(Path(self.temp.name, "files"))})

    def open_manager(self):
        return engine.Manager(Path(self.temp.name, "data"))

    def tearDown(self):
        self.manager.close()
        self.site.shutdown()
        self.site.server_close()
        self.temp.cleanup()

    def until(self, test, seconds=25):
        end = time.time() + seconds
        while time.time() < end:
            if test():
                return
            time.sleep(0.03)
        self.fail("Timed out: " + json.dumps(self.manager.snapshot()["items"], indent=1))

    def finish(self, item_id, status="done"):
        self.until(lambda: self.manager.items[item_id]["status"] == status)
        return self.manager.items[item_id]

    def check(self, item, data=None):
        self.assertEqual(hashlib.sha256(Path(item["path"]).read_bytes()).digest(), hashlib.sha256(data or DATA).digest())
        self.assertFalse(Path(item["path"] + ".part").exists())


class Downloads(Case):
    def test_uses_many_connections_and_sorts(self):
        item = self.finish(self.manager.add(self.base + "/film.mp4"))
        self.check(item)
        self.assertEqual(Path(item["path"]).parent.name, "Video")
        self.assertGreater(len(Site.ranges), 4)

    def test_server_without_ranges(self):
        item = self.finish(self.manager.add(self.base + "/plain.zip"))
        self.check(item)
        self.assertFalse(item["resumable"])

    def test_dropped_connections_are_retried(self):
        Site.drops = 3
        self.check(self.finish(self.manager.add(self.base + "/a.zip")))

    def test_dropped_plain_connection_is_retried(self):
        Site.drops = 2
        self.check(self.finish(self.manager.add(self.base + "/plain.zip")))

    def test_empty_file(self):
        item = self.finish(self.manager.add(self.base + "/empty.txt"))
        self.assertEqual(os.path.getsize(item["path"]), 0)

    def start_partial(self):
        Site.delay = 0.05
        item_id = self.manager.add(self.base + "/big.iso")
        self.until(lambda: self.manager.items[item_id]["done"] > 1024 * 1024)
        self.manager.action(item_id, "pause")
        self.until(lambda: item_id not in self.manager.runs)
        Site.delay = 0
        Site.ranges.clear()
        return item_id

    def test_resume_after_restart_continues(self):
        item_id = self.start_partial()
        done = self.manager.items[item_id]["done"]
        self.manager.close()
        self.manager = self.open_manager()
        self.assertEqual(self.manager.items[item_id]["status"], "paused")
        self.manager.action(item_id, "resume")
        self.check(self.finish(item_id))
        fetched = sum(end - start + 1 for start, end in Site.ranges)
        self.assertLessEqual(fetched, len(DATA) - done + 10)

    def test_changed_file_starts_over(self):
        item_id = self.start_partial()
        Site.etag, Site.data = '"v2"', os.urandom(len(DATA))
        self.manager.action(item_id, "resume")
        self.check(self.finish(item_id), Site.data)

    def test_remove_deletes_only_partial_data(self):
        item_id = self.start_partial()
        part = Path(self.manager.items[item_id]["path"] + ".part")
        self.assertTrue(part.exists())
        self.manager.action(item_id, "remove")
        self.until(lambda: not part.exists())
        item = self.finish(self.manager.add(self.base + "/keep.zip"))
        self.manager.action(item["id"], "remove")
        time.sleep(0.2)
        self.assertTrue(Path(item["path"]).exists())

    def test_same_name_is_not_overwritten(self):
        paths = {self.finish(self.manager.add(self.base + f"/a.zip?{n}"))["path"] for n in range(3)}
        self.assertEqual(len(paths), 3)

    def test_errors_are_explained(self):
        self.assertIn("no longer", self.finish(self.manager.add(self.base + "/missing.zip"), "failed")["error"])
        self.assertIn("web page", self.finish(self.manager.add(self.base + "/page"), "failed")["error"])

    def test_server_name_cannot_escape_folder(self):
        item = self.finish(self.manager.add(self.base + "/named"))
        self.assertEqual(Path(item["path"]).parent, Path(self.temp.name, "files", "Documents"))
        self.assertIn("résumé.pdf", item["name"])

    def test_cookies_stay_on_their_site_and_off_disk(self):
        self.finish(self.manager.add(self.base + "/away", cookies="secret=1", kind="file"))
        self.assertEqual(Site.cookies["/away"], "secret=1")
        self.assertIsNone(Site.cookies["/landed.bin"])
        self.assertNotIn("secret", self.manager.data_file.read_text())
        self.assertNotIn("secret", json.dumps(self.manager.snapshot()))

    def test_speed_limit(self):
        self.manager.update_settings({"speed_limit_kb": 3072})
        started = time.time()
        self.finish(self.manager.add(self.base + "/a.zip"))
        self.assertGreater(time.time() - started, 1.6)

    def test_schedule_and_queue_limit(self):
        self.assertTrue(engine.in_window("23:00", "06:00", "02:00"))
        self.assertFalse(engine.in_window("23:00", "06:00", "12:00"))
        self.manager.closing.set()
        self.manager.ticker.join()
        self.manager.update_settings({"max_active": 2, "schedule_start": "01:00", "schedule_stop": "07:00"})
        Site.delay = 0.05
        later = self.manager.add(self.base + "/later.zip", later=True)
        for n in range(3):
            self.manager.add(self.base + f"/{n}.zip")
        self.manager._schedule("12:00")
        states = [i["status"] for i in self.manager.items.values()]
        self.assertEqual((states.count("active"), self.manager.items[later]["status"]), (2, "queued"))


class Organizing(unittest.TestCase):
    def test_names(self):
        self.assertEqual(organizer.safe_name("con.txt"), "_con.txt")
        self.assertEqual(organizer.safe_name("../../x?.pdf"), "_.._x_.pdf")
        self.assertLessEqual(len(organizer.safe_name("é" * 400 + ".mp4").encode()), 180)

    def test_rules_win(self):
        settings = {**engine.DEFAULT_SETTINGS, "folder": "/d", "rules": [{"match": "invoice", "folder": "../Work/In"}]}
        self.assertEqual(organizer.choose_folder("Invoice 1.pdf", "http://a.b/", settings)[1], Path("/d/Work/In"))

    def test_bad_links(self):
        for bad in ("file:///etc/passwd", "javascript:1", "", "http://", None):
            with self.assertRaises(ValueError):
                net.clean_url(bad)


class Updates(unittest.TestCase):
    def test_newer_library_is_downloaded_and_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            version = updates.fetch(folder, "2020.1.1")
            self.assertTrue(Path(folder, version, "yt_dlp", "__init__.py").exists())
            self.assertTrue(Path(folder, version, "yt_dlp_ejs").exists())
            self.assertIsNone(updates.fetch(folder, version))


class Api(Case):
    def setUp(self):
        super().setUp()
        self.web = server.create(self.manager, 0)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.address = f"http://127.0.0.1:{self.web.server_port}"

    def tearDown(self):
        self.web.shutdown()
        self.web.server_close()
        super().tearDown()

    def call(self, path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen(urllib.request.Request(self.address + path, data, headers)) as response:
            return json.load(response)

    def test_grab_lists_files(self):
        links = self.call("/api/grab", {"url": self.base + "/page"}, Origin=self.address)["links"]
        self.assertEqual([l["name"] for l in links], ["a b.pdf", "get", "p.png"])
        self.assertEqual(links[0]["text"], "Report")

    def test_quit_stops_the_server(self):
        self.call("/api/quit", {}, Origin=self.address)
        time.sleep(1)
        self.web.socket.settimeout(0.1)
        self.assertTrue(self.web._BaseServer__is_shut_down.is_set())

    def test_other_websites_are_refused(self):
        attempts = [({"url": "http://x/a.zip"}, {"Origin": "https://evil.example"}), ({"url": "http://x/a.zip"}, {}),
                    (None, {"Host": "evil.example"}), (None, {"Origin": "https://evil.example"})]
        for body, headers in attempts:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.call("/api/add" if body else "/api/state", body, **headers)
            self.assertEqual(caught.exception.code, 403)
            caught.exception.close()
        self.assertEqual(self.manager.items, {})


if __name__ == "__main__":
    unittest.main()
