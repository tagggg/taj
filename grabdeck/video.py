"""Videos from platforms, through the open-source yt-dlp library."""
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .organizer import extension, url_filename

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

QUALITIES = ("best", "1080", "720", "480", "audio")


def version():
    return yt_dlp.version.__version__ if yt_dlp else ""


def js_runtimes():
    """YouTube needs a JavaScript runtime. The packaged app carries its own Deno."""
    bundled = Path(getattr(sys, "_MEIPASS", ""), "deno.exe" if sys.platform == "win32" else "deno")
    deno = {"path": str(bundled)} if hasattr(sys, "_MEIPASS") and bundled.exists() else {}
    return {"deno": deno, **{name: {} for name in ("node", "bun") if shutil.which(name)}}


def ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return None


def is_video_page(url):
    """True for a stream playlist or a page on a site yt-dlp specifically supports."""
    if extension(url_filename(url)) in ("m3u8", "mpd"):
        return True
    if yt_dlp is None or urlsplit(url).path in ("", "/"):
        return False
    return any(ie.IE_NAME != "generic" and ie.suitable(url)
               for ie in yt_dlp.extractor.gen_extractor_classes())


def format_for(quality, has_ffmpeg):
    if quality == "audio":
        return "ba[ext=m4a]/ba/b"
    limit = "" if quality == "best" else f"[height<={quality}]"
    single = f"b{limit}/b"
    # Separate picture and sound need ffmpeg to join them.
    return f"bv*{limit}[ext=mp4]+ba[ext=m4a]/bv*{limit}+ba/{single}" if has_ffmpeg else single


def download(url, folder, quality, referer, rate_limit, on_progress, on_stage):
    """Download one video and return its final path. on_progress may raise to stop."""
    if yt_dlp is None:
        raise RuntimeError("Video support is missing. Run: pip install -r requirements.txt")
    ffmpeg = ffmpeg_path()
    options = {
        "format": format_for(quality, bool(ffmpeg)),
        "paths": {"home": str(folder)},
        "outtmpl": "%(title).120B [%(id).40B].%(ext)s",
        "windowsfilenames": True,
        "noplaylist": True,
        "playlist_items": "1",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "color": "never",
        "retries": 5,
        "concurrent_fragment_downloads": 4,
        "progress_hooks": [on_progress],
        "postprocessor_hooks": [lambda d: on_stage(d.get("postprocessor", ""))],
    }
    options["js_runtimes"] = js_runtimes()
    if ffmpeg:
        options["ffmpeg_location"] = ffmpeg
        options["merge_output_format"] = "mp4/mkv"
        if quality == "audio":  # give sound-only files a name music players accept
            options["postprocessors"] = [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4>m4a"}]
    if rate_limit:
        options["ratelimit"] = rate_limit
    if referer:
        options["http_headers"] = {"Referer": referer}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url)
        if info and info.get("entries") is not None:
            info = next((e for e in info["entries"] if e), None)
        if not info or not info.get("requested_downloads"):
            raise RuntimeError("No downloadable video was found on that page.")
        return info["requested_downloads"][0]["filepath"]
