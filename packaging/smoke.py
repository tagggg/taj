"""Check the finished executable: start it, join a video stream, use updates, quit."""
import functools
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import imageio_ffmpeg
import yt_dlp
import yt_dlp_ejs

EXE = str(Path(sys.argv[1]).resolve())
APP = "http://127.0.0.1:17654"
work = Path(tempfile.mkdtemp())
data = work / "data"


def call(path, body=None):
    raw = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(APP + path, raw, {"Origin": APP}), timeout=10) as response:
        return json.load(response)


def start():
    process, began = subprocess.Popen([EXE, "--no-window", "--data", str(data)]), time.time()
    while True:
        try:
            state = call("/api/state")
            print(f"started in {time.time() - began:.0f} s, video library {state['video_version']}")
            return process, state
        except OSError:
            if time.time() - began > 90 or process.poll() is not None:
                raise SystemExit("The app did not start: " + log())
            time.sleep(0.5)


def stop(process):
    call("/api/quit", {})
    process.wait(30)


def log():
    path = data / "log.txt"
    return path.read_text("utf-8") if path.exists() else "(no log)"


def download(url, seconds, **extra):
    item_id = call("/api/add", {"url": url, **extra})["id"]
    end = time.time() + seconds
    while time.time() < end:
        item = next(i for i in call("/api/state")["items"] if i["id"] == item_id)
        if item["status"] in ("done", "failed"):
            break
        time.sleep(0.5)
    print({k: item[k] for k in ("status", "name", "size", "error")})
    return item


site = work / "site"
site.mkdir()
ffmpeg = [imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y"]
subprocess.run([*ffmpeg, "-f", "lavfi", "-i", "testsrc=d=4:s=320x180", "-f", "lavfi", "-i", "sine=d=4",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "clip.mp4"], cwd=site, check=True)
for drop, name in (("-an", "v"), ("-vn", "a")):
    subprocess.run([*ffmpeg, "-i", "clip.mp4", drop, "-c", "copy", "-hls_playlist_type", "vod", f"{name}.m3u8"], cwd=site, check=True)
(site / "master.m3u8").write_text(
    '#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="en",DEFAULT=YES,URI="a.m3u8"\n'
    '#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=320x180,CODECS="avc1.64001e,mp4a.40.2",AUDIO="a"\nv.m3u8\n')
web = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(SimpleHTTPRequestHandler, directory=site))
threading.Thread(target=web.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{web.server_port}"

process, state = start()
assert state["video_version"] and state["ffmpeg"], state
assert Path(state["extension"], "manifest.json").exists(), state["extension"]
call("/api/settings", {"folder": str(work / "files")})
assert download(base + "/clip.mp4", 30)["status"] == "done"
joined = download(base + "/master.m3u8", 60)
assert joined["status"] == "done", log()
probe = subprocess.run([ffmpeg[0], "-i", joined["path"]], capture_output=True, text=True).stderr
assert "Video:" in probe and "Audio:" in probe, probe
if "--youtube" in sys.argv:  # informational: YouTube often refuses data-centre addresses
    download("https://www.youtube.com/watch?v=jNQXAC9IVRw", 60, quality="480")
stop(process)

# A downloaded library must win over the bundled one, and a broken one must be ignored.
library = data / "video-library"
newer = library / "9998.1.1"
for package in (yt_dlp, yt_dlp_ejs):
    source = Path(package.__file__).parent
    shutil.copytree(source, newer / source.name)
(newer / "yt_dlp" / "version.py").open("a").write("\n__version__ = '9998.1.1'\n")
process, state = start()
assert state["video_version"] == "9998.1.1", (state["video_version"], log())
stop(process)
(library / "9999.1.1" / "yt_dlp").mkdir(parents=True)
(library / "9999.1.1" / "yt_dlp" / "__init__.py").write_text("raise RuntimeError('broken')")
process, state = start()
assert state["video_version"] not in ("", "9998.1.1"), (state["video_version"], log())
stop(process)
print("All checks passed.\n" + log())
