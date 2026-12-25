"""Keeps the video library fresh inside the packaged app, where pip is not available.

Video sites change often. A newer yt-dlp is fetched from PyPI in the background,
checked against PyPI's checksum, and used from the next start.
"""
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import sys
import zipfile
from importlib import metadata
from pathlib import Path

from .net import open_url

PYPI = "https://pypi.org/pypi"


def number(version):
    return tuple(int(part) for part in re.findall(r"\d+", version))


def _bundled():
    try:
        return number(metadata.version("yt-dlp"))
    except metadata.PackageNotFoundError:
        return ()


def activate(library):
    """Prefer a downloaded library newer than the bundled one. Call before importing video."""
    folders = [f for f in Path(library).glob("*") if f.is_dir() and re.fullmatch(r"[\d.]+", f.name)]
    newest = max(folders, key=lambda f: number(f.name), default=None)
    if newest is None or number(newest.name) <= _bundled():
        return
    sys.path.insert(0, str(newest))
    try:
        importlib.import_module("yt_dlp")
    except Exception as error:  # unusable download: fall back to the bundled copy
        print("Ignoring the downloaded video library:", error)
        sys.path.remove(str(newest))
        for name in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
            del sys.modules[name]


def _release(package, version=""):
    with open_url(f"{PYPI}/{package}/{version + '/' if version else ''}json") as response:
        return json.load(response)


def _unpack_wheel(release, folder):
    wheel = next(f for f in release["urls"] if f["filename"].endswith("-py3-none-any.whl"))
    with open_url(wheel["url"]) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != wheel["digests"]["sha256"]:
        raise ValueError("The video library download was damaged.")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(folder)


def fetch(library, current):
    """Download the newest video library if it is newer than the one in use."""
    release = _release("yt-dlp")
    version = release["info"]["version"]
    target = Path(library, version)
    if number(version) <= number(current) or target.exists():
        return None
    temp = Path(library, "incoming")
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    _unpack_wheel(release, temp)
    for need in release["info"]["requires_dist"] or []:
        helper = re.match(r"yt-dlp-ejs==([\d.]+)", need)
        if helper:
            _unpack_wheel(_release("yt-dlp-ejs", helper[1]), temp)
            break
    os.replace(temp, target)
    for old in Path(library).iterdir():
        if old.name not in (version, current):
            shutil.rmtree(old, ignore_errors=True)
    return version
