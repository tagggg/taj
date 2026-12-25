"""Decides what a download is called and which folder it lands in."""
import mimetypes
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

DEFAULT_CATEGORIES = {
    "Video": "mp4 mkv webm avi mov wmv flv m4v mpg mpeg ts 3gp m3u8 mpd",
    "Music": "mp3 m4a wav flac aac ogg opus wma",
    "Documents": "pdf doc docx xls xlsx ppt pptx txt csv rtf odt ods odp epub dwg dxf",
    "Programs": "exe msi apk dmg pkg deb rpm appimage iso img bat jar",
    "Archives": "zip rar 7z tar gz bz2 xz tgz zst cab",
    "Images": "jpg jpeg png gif webp svg bmp tif tiff heic psd",
}
OTHER = "Other"
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10))}


def extension(name):
    return Path(name).suffix.lower().lstrip(".")


def url_filename(url):
    return unquote(urlsplit(url).path.rsplit("/", 1)[-1])


def safe_name(name, fallback="download"):
    """Make any server-supplied name safe as one filename on Windows, macOS and Linux."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name or "").strip(" .")
    if not name:
        return fallback
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    stem, suffix = Path(name).stem, Path(name).suffix[:16]
    # Most Linux filesystems limit a name to 255 bytes; leave room for " (n).part".
    while len((stem + suffix).encode("utf-8", "replace")) > 180:
        stem = stem[:-1]
    return (stem + suffix).encode("utf-8", "replace").decode()


def name_from_headers(headers, url):
    header = headers.get("Content-Disposition") or ""
    name = ""
    encoded = re.search(r"filename\*\s*=\s*([\w-]+)'[^']*'([^;]+)", header, re.I)
    if encoded:
        try:
            name = unquote(encoded[2].strip().strip('"'), encoding=encoded[1])
        except LookupError:
            pass
    if not name:
        plain = re.search(r'filename\s*=\s*(?:"([^"]*)"|([^;]+))', header, re.I)
        if plain:
            name = (plain[1] if plain[1] is not None else plain[2]).strip()
            try:  # http.client decodes headers as latin-1; most servers mean UTF-8
                name = name.encode("latin-1").decode("utf-8")
            except UnicodeError:
                pass
    name = safe_name(name or url_filename(url))
    if not extension(name):
        kind = (headers.get("Content-Type") or "").split(";")[0].strip()
        if kind != "application/octet-stream":
            name += mimetypes.guess_extension(kind) or ""
    return name


def categorize(name, categories):
    ext = extension(name)
    for category, extensions in categories.items():
        if ext and ext in extensions.lower().replace(",", " ").split():
            return category
    return OTHER


def choose_folder(name, url, settings):
    """Return (category, folder). The first rule whose text is in the name or site wins."""
    category = categorize(name, settings["categories"])
    haystack = f"{urlsplit(url).hostname or ''} {name}".lower()
    for rule in settings["rules"]:
        if rule["match"].lower() in haystack:
            parts = [safe_name(p) for p in re.split(r"[\\/]+", rule["folder"]) if p.strip(" .")]
            return category, Path(settings["folder"], *parts)
    return category, Path(settings["folder"]) / safe_name(category)
