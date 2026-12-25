"""Download queue: multi-connection transfers, pause/resume, retry, speed limit, schedule."""
import json
import os
import re
import threading
import time
import urllib.error
import uuid
from datetime import datetime
from http.client import HTTPException
from pathlib import Path

from . import net, organizer, video

CHUNK = 64 * 1024
MIN_PIECE = 1024 * 1024
MAX_PIECE = 16 * 1024 * 1024
RETRIES = 5

DEFAULT_SETTINGS = {
    "folder": str(Path.home() / "Downloads" / "GrabDeck"),
    "connections": 8,
    "max_active": 3,
    "speed_limit_kb": 0,
    "schedule_start": "01:00",
    "schedule_stop": "07:00",
    "categories": organizer.DEFAULT_CATEGORIES,
    "rules": [],
}
PRIVATE = ("pieces", "validator", "temp_files")  # saved, but not sent to the window


class Stopped(Exception):
    """The user paused or removed the download."""


class Failed(Exception):
    """A problem retrying will not fix. The message is shown to the user."""


class Changed(Exception):
    """The file on the server is not the one we started downloading."""


def validate_settings(changes, current):
    new = {**current}
    limits = {"connections": (1, 32), "max_active": (1, 20), "speed_limit_kb": (0, 10_000_000)}
    for key, value in changes.items():
        if key in limits:
            low, high = limits[key]
            new[key] = max(low, min(high, int(value)))
        elif key == "folder":
            folder = Path(str(value).strip()).expanduser()
            if not folder.is_absolute():
                raise ValueError("The download folder must be a full path.")
            new[key] = str(folder)
        elif key in ("schedule_start", "schedule_stop"):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(value)):
                raise ValueError("Schedule times must look like 01:30.")
            new[key] = value
        elif key == "categories":
            new[key] = {str(k).strip(): str(v) for k, v in dict(value).items() if str(k).strip()}
        elif key == "rules":
            new[key] = [{"match": str(r["match"]).strip(), "folder": str(r["folder"]).strip()}
                        for r in value if str(r["match"]).strip() and str(r["folder"]).strip()]
    return new


def in_window(start, stop, now):
    """HH:MM strings compare correctly as text. A window may cross midnight."""
    return start <= now < stop if start <= stop else now >= start or now < stop


class RateLimiter:
    def __init__(self):
        self.lock, self.next_free = threading.Lock(), 0.0

    def wait(self, size, rate, stop):
        if not rate:
            return
        with self.lock:
            now = time.monotonic()
            self.next_free = max(self.next_free, now) + size / rate
            delay = self.next_free - now
        stop.wait(delay)


class Run:
    """One attempt at a download. A paused run may linger briefly while sockets close."""

    def __init__(self):
        self.stop = threading.Event()
        self.thread = None


class Manager:
    def __init__(self, data_dir):
        self.lock = threading.RLock()
        self.save_lock = threading.Lock()
        self.data_file = Path(data_dir) / "state.json"
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        self.settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        self.items, self.runs, self.cookies = {}, {}, {}
        self.speeds, self.samples = {}, {}
        self.limiter = RateLimiter()
        self.dirty = False
        self.closing = threading.Event()
        self._load()
        self.ticker = threading.Thread(target=self._tick, daemon=True)
        self.ticker.start()

    # ---- saved state ----
    def _load(self):
        if not self.data_file.exists():
            return
        try:
            saved = json.loads(self.data_file.read_text("utf-8"))
            self.settings.update(saved["settings"])
            self.items = {i["id"]: i for i in saved["items"]}
        except (ValueError, KeyError, TypeError):
            # Keep the damaged file for recovery instead of overwriting it.
            os.replace(self.data_file, self.data_file.with_suffix(f".broken-{int(time.time())}"))
        for item in self.items.values():
            if item["status"] == "active":
                item["status"] = "queued"

    def save(self):
        with self.save_lock:
            with self.lock:
                text = json.dumps({"settings": self.settings, "items": list(self.items.values())})
                self.dirty = False
            self.data_file.parent.mkdir(parents=True, exist_ok=True)
            temp = self.data_file.with_suffix(".tmp")
            temp.write_text(text, "utf-8")
            os.replace(temp, self.data_file)

    def close(self):
        self.closing.set()
        with self.lock:
            runs = list(self.runs.values())
        for run in runs:
            run.stop.set()
        for run in runs:
            run.thread.join(3)
        self.ticker.join(3)
        self.save()

    # ---- commands ----
    def add(self, url, kind="auto", quality="best", later=False, referer="", cookies="",
            filename="", check=False):
        url = net.clean_url(url)
        if quality not in video.QUALITIES:
            raise ValueError("Unknown quality.")
        explicit = kind == "file"
        if kind not in ("file", "video"):
            known = organizer.extension(organizer.url_filename(url)) in net.KNOWN_EXTENSIONS - {"m3u8", "mpd"}
            kind = "video" if not known and video.is_video_page(url) else "file"
        item = {
            "id": uuid.uuid4().hex, "url": url, "kind": kind, "quality": quality, "later": bool(later),
            "referer": str(referer or ""), "name": organizer.safe_name(filename or organizer.url_filename(url) or url),
            "wanted_name": organizer.safe_name(filename) if filename else "", "allow_page": explicit,
            "category": "Video" if kind == "video" else organizer.OTHER, "folder": "", "path": "",
            "size": 0, "done": 0, "status": "queued", "stage": "", "error": "", "resumable": True,
            "added": time.time(), "finished": 0, "validator": "", "pieces": [], "temp_files": [],
        }
        if check:  # the browser asks us to prove we can fetch it before it lets go
            headers = {"Referer": item["referer"], "Cookie": cookies, "Range": "bytes=0-0"}
            with net.open_url(url, headers) as response:
                if "text/html" in (response.headers.get("Content-Type") or ""):
                    raise ValueError("The site returned a web page instead of the file.")
        with self.lock:
            for other in self.items.values():
                if other["url"] == url and other["quality"] == quality and other["kind"] == kind \
                        and other["status"] in ("queued", "active", "paused"):
                    if cookies:
                        self.cookies[other["id"]] = cookies
                    return other["id"]
            self.items[item["id"]] = item
            if cookies:
                self.cookies[item["id"]] = cookies  # memory only, never written to disk
        self.save()
        return item["id"]

    def action(self, item_id, action):
        with self.lock:
            item = self.items.get(item_id)
            if not item:
                raise ValueError("That download is no longer in the list.")
            run = self.runs.get(item_id)
            if action == "pause" and item["status"] in ("queued", "active"):
                item["status"] = "paused"
                if run:
                    run.stop.set()
            elif action == "resume" and item["status"] in ("paused", "failed", "queued"):
                item.update(status="queued", error="", later=False)
            elif action == "remove":
                del self.items[item_id]
                self.cookies.pop(item_id, None)
                if run:
                    run.stop.set()
                threading.Thread(target=self._clean_up, args=(item, run), daemon=True).start()
        self.save()

    def _clean_up(self, item, run):
        """Delete partial data of a removed download. Finished files are never touched."""
        if run:
            run.thread.join()
        if item["status"] == "done":
            return
        leftovers = [item["path"] + ".part"] if item["path"] else []
        for path in leftovers + item["temp_files"]:
            try:
                os.remove(path)
            except OSError:
                pass

    def update_settings(self, changes):
        with self.lock:
            self.settings = validate_settings(changes, self.settings)
        self.save()

    def snapshot(self):
        with self.lock:
            items = [{**{k: v for k, v in i.items() if k not in PRIVATE},
                      "speed": self.speeds.get(i["id"], 0) if i["status"] == "active" else 0}
                     for i in self.items.values()]
            settings = json.loads(json.dumps(self.settings))
        items.sort(key=lambda i: -i["added"])
        return {"items": items, "settings": settings,
                "video_support": video.yt_dlp is not None, "ffmpeg": video.ffmpeg_path() is not None}

    # ---- scheduling ----
    def _tick(self):
        last_save = time.monotonic()
        while not self.closing.wait(0.5):
            try:
                self._schedule(datetime.now().strftime("%H:%M"))
                self._measure()
                if self.dirty and time.monotonic() - last_save > 2:
                    self.save()
                    last_save = time.monotonic()
            except Exception as error:  # the queue must outlive a full disk or similar
                print("GrabDeck:", error)

    def _schedule(self, now):
        with self.lock:
            window = in_window(self.settings["schedule_start"], self.settings["schedule_stop"], now)
            for item in self.items.values():
                if item["later"] and item["status"] == "active" and not window:
                    item["status"] = "queued"
                    if item["id"] in self.runs:
                        self.runs[item["id"]].stop.set()
            free = self.settings["max_active"] - len(self.runs)
            for item in sorted(self.items.values(), key=lambda i: i["added"]):
                if free <= 0:
                    break
                if item["status"] == "queued" and item["id"] not in self.runs and (window or not item["later"]):
                    run = Run()
                    run.thread = threading.Thread(target=self._run, args=(item, run), daemon=True)
                    item["status"], self.runs[item["id"]] = "active", run
                    run.thread.start()
                    free -= 1

    def _measure(self):
        with self.lock:
            now = time.monotonic()
            for item_id in list(self.samples):
                if item_id not in self.runs:
                    del self.samples[item_id]
                    self.speeds.pop(item_id, None)
            for item_id in self.runs:
                item = self.items.get(item_id)
                if not item:
                    continue
                then, done = self.samples.get(item_id, (now, item["done"]))
                if now > then:
                    current = max(0, item["done"] - done) / (now - then)
                    old = self.speeds.get(item_id)
                    self.speeds[item_id] = current if old is None else old * 0.7 + current * 0.3
                self.samples[item_id] = (now, item["done"])

    def _run(self, item, run):
        status, error = "done", ""
        try:
            (self._video if item["kind"] == "video" else self._file)(item, run)
        except Stopped:
            status = ""
        except Exception as problem:
            status, error = "failed", self._explain(problem)
        with self.lock:
            # A pause that raced with a normal finish must not hide the finished file.
            if status == "done" or (status and not run.stop.is_set()):
                item.update(status=status, error=error, stage="")
                if status == "done":
                    item.update(finished=time.time(), pieces=[], temp_files=[])
                    self.cookies.pop(item["id"], None)
            item["stage"] = ""
            self.runs.pop(item["id"], None)
        self.save()

    @staticmethod
    def _explain(problem):
        if isinstance(problem, urllib.error.HTTPError):
            hints = {401: "The site needs you to log in. Send it from the browser extension.",
                     403: "The site refused. The link may have expired; get it again from the page.",
                     404: "The file is no longer at that link.", 410: "The file is no longer at that link."}
            return hints.get(problem.code, f"The site answered with error {problem.code}.")
        text = re.sub(r"\x1b\[[\d;]*m", "", str(problem)).removeprefix("ERROR: ")
        return text.split("; please report this issue")[0][:400] or type(problem).__name__

    # ---- videos ----
    def _video(self, item, run):
        with self.lock:
            settings = self.settings
        audio = item["quality"] == "audio"
        category = "Music" if audio else "Video"
        _, folder = organizer.choose_folder("x.mp3" if audio else "x.mp4", item["url"],
                                            {**settings, "categories": {category: "mp3 mp4"}})
        folder.mkdir(parents=True, exist_ok=True)

        def progress(event):
            if run.stop.is_set():
                raise Stopped
            with self.lock:
                title = (event.get("info_dict") or {}).get("title")
                if title:
                    item["name"] = title
                item["done"] = int(event.get("downloaded_bytes") or 0)
                item["size"] = int(event.get("total_bytes") or event.get("total_bytes_estimate") or 0)
                for path in (event.get("tmpfilename"), event.get("filename")):
                    if path and path not in item["temp_files"]:
                        item["temp_files"].append(path)
                self.dirty = True

        def stage(_name):
            item["stage"] = "Joining picture and sound"

        with self.lock:
            item.update(folder=str(folder), category=category)
        path = video.download(item["url"], folder, item["quality"], item["referer"],
                              settings["speed_limit_kb"] * 1024, progress, stage)
        size = os.path.getsize(path)
        with self.lock:
            item.update(path=path, name=os.path.basename(path), done=size, size=size)

    # ---- files ----
    def _headers(self, item, **extra):
        return {"Referer": item["referer"], "Cookie": self.cookies.get(item["id"], ""), **extra}

    def _probe(self, item):
        """Learn name, size and whether the server allows several connections."""
        try:
            response = net.open_url(item["url"], self._headers(item, Range="bytes=0-0"))
        except urllib.error.HTTPError as error:
            if error.code in (401, 404, 410):
                raise
            response = net.open_url(item["url"], self._headers(item))  # some servers dislike Range
        with response:
            headers = response.headers
            part = re.fullmatch(r"bytes 0-0/(\d+)", headers.get("Content-Range", "").strip())
            ranged = response.status == 206 and part is not None
            size = int(part[1]) if ranged else int(headers.get("Content-Length") or 0)
            etag = headers.get("ETag") or ""
            validator = etag if etag and not etag.startswith("W/") else headers.get("Last-Modified") or ""
            name = item["wanted_name"] or organizer.name_from_headers(headers, response.url)
            page = "text/html" in (headers.get("Content-Type") or "")
        if page and not item["allow_page"] and organizer.extension(organizer.url_filename(item["url"])) not in ("html", "htm"):
            raise Failed("That link is a web page, not a file. Use Grab a page to list the files on it.")
        return name, size, ranged, validator

    def _reserve(self, item, name):
        """Pick a path nothing else uses, on disk or in the queue."""
        with self.lock:
            category, folder = organizer.choose_folder(name, item["url"], self.settings)
            folder.mkdir(parents=True, exist_ok=True)
            taken = {i["path"].lower() for i in self.items.values() if i is not item and i["path"]}
            path, number = folder / name, 1
            while path.exists() or Path(f"{path}.part").exists() or str(path).lower() in taken:
                path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
                number += 1
            item.update(name=path.name, category=category, folder=str(folder), path=str(path))

    def _file(self, item, run):
        for attempt in range(3):
            try:
                return self._transfer(item, run)
            except Changed:
                with self.lock:
                    item.update(pieces=[], done=0)
        raise Failed("The file keeps changing on the server.")

    def _transfer(self, item, run):
        name, size, ranged, validator = self._retrying(run, lambda: self._probe(item))
        if run.stop.is_set():
            raise Stopped
        with self.lock:
            connections = self.settings["connections"]
        if not item["path"]:
            self._reserve(item, name)
        part = Path(item["path"] + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            reusable = (ranged and item["pieces"] and item["size"] == size
                        and item["validator"] == validator and part.exists() and part.stat().st_size == size)
            if not reusable:
                step = max(MIN_PIECE, min(MAX_PIECE, size // (connections * 4) or 1))
                item["pieces"] = ([[start, min(start + step, size), 0] for start in range(0, size, step)]
                                  if ranged else [[0, size, 0]])
                with open(part, "wb") as file:
                    if ranged:
                        file.truncate(size)
            item.update(size=size, resumable=ranged, validator=validator,
                        done=sum(p[2] for p in item["pieces"]))
            pending = [p for p in item["pieces"] if p[0] + p[2] < p[1]] if ranged else list(item["pieces"])

        problems, halt = [], threading.Event()

        def worker():
            try:
                while not (halt.is_set() or run.stop.is_set()):
                    with self.lock:
                        if not pending:
                            return
                        piece = pending.pop(0)
                    self._retrying(run, lambda: self._fetch(item, run, halt, part, piece, ranged), piece, halt)
            except BaseException as problem:
                problems.append(problem)
                halt.set()

        workers = [threading.Thread(target=worker, daemon=True) for _ in range(min(connections, len(pending)))]
        for thread in workers:
            thread.start()
        for thread in workers:
            thread.join()
        if run.stop.is_set():
            raise Stopped
        if problems:
            raise next((p for p in problems if isinstance(p, Changed)), problems[0])
        if ranged and any(p[0] + p[2] != p[1] for p in item["pieces"]):
            raise Failed("The download ended early. Press resume.")
        with self.lock:
            if Path(item["path"]).exists():  # someone created this name meanwhile
                self._reserve(item, item["name"])
            os.replace(part, item["path"])
            item["done"] = item["size"] = os.path.getsize(item["path"])

    def _retrying(self, run, work, piece=None, halt=None):
        failures = 0
        while True:
            before = piece[2] if piece else 0
            try:
                return work()
            except urllib.error.HTTPError as error:
                if error.code not in (408, 429, 500, 502, 503, 504):
                    raise
                problem = error
            except (OSError, HTTPException) as error:
                if getattr(error, "errno", None) == 28:
                    raise Failed("The disk is full.") from None
                if isinstance(error, (PermissionError, FileNotFoundError)):
                    raise
                problem = error
            failures = 0 if piece and piece[2] > before else failures + 1
            if failures >= RETRIES:
                raise problem
            if run.stop.wait(min(2 ** failures, 15)):
                raise Stopped
            if halt and halt.is_set():
                return None

    def _fetch(self, item, run, halt, part, piece, ranged):
        start, end, done = piece
        if ranged:
            headers = self._headers(item, Range=f"bytes={start + done}-{end - 1}")
            if item["validator"]:
                headers["If-Range"] = item["validator"]
        else:
            headers = self._headers(item)
            with self.lock:  # this server cannot continue, so start over
                piece[2] = item["done"] = 0
        with net.open_url(item["url"], headers) as response:
            if ranged:
                expected = f"bytes {start + done}-{end - 1}/{item['size']}"
                if response.status != 206 or response.headers.get("Content-Range", "").strip() != expected:
                    raise Changed
            with open(part, "r+b", buffering=0) as file:
                file.seek(start + piece[2])
                if not ranged:
                    file.truncate()
                while not ranged or start + piece[2] < end:
                    if run.stop.is_set() or halt.is_set():
                        return
                    limit = min(CHUNK, end - start - piece[2]) if ranged else CHUNK
                    data = response.read(limit)
                    if not data:
                        break
                    file.write(data)
                    with self.lock:
                        piece[2] += len(data)
                        item["done"] += len(data)
                        self.dirty = True
                        rate = self.settings["speed_limit_kb"] * 1024
                    self.limiter.wait(len(data), rate, run.stop)
        if (ranged or end) and start + piece[2] < end:
            raise ConnectionError("The connection closed before the file was complete.")
