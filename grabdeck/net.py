"""HTTP helpers shared by the downloader and the page grabber."""
import re
import urllib.request
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from .organizer import DEFAULT_CATEGORIES, extension, url_filename

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
TIMEOUT = 30
KNOWN_EXTENSIONS = {e for group in DEFAULT_CATEGORIES.values() for e in group.split()}


def clean_url(url):
    url = str(url or "").strip()
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError
        netloc = parts.netloc if parts.netloc.isascii() else parts.netloc.encode("idna").decode()
    except ValueError:  # includes UnicodeError
        raise ValueError("That is not a valid http(s) link.") from None
    keep = "%/:=&?~+!$,;'@()*[]"
    return urlunsplit((parts.scheme, netloc, quote(parts.path, keep), quote(parts.query, keep), ""))


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new and urlsplit(new.full_url)[:2] != urlsplit(req.full_url)[:2]:
            new.remove_header("Cookie")  # never hand one site's login to another
        return new


_opener = urllib.request.build_opener(_Redirects)


def open_url(url, headers=None):
    merged = {"User-Agent": USER_AGENT, "Accept": "*/*", **{k: v for k, v in (headers or {}).items() if v}}
    return _opener.open(urllib.request.Request(url, headers=merged), timeout=TIMEOUT)


class _Links(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base, self.found, self.current = base, {}, None

    def add(self, url, text="", forced=False):
        try:
            url = clean_url(urljoin(self.base, url))
        except ValueError:
            return None
        if not forced and extension(url_filename(url)) not in KNOWN_EXTENSIONS:
            return None
        return self.found.setdefault(url, {"url": url, "name": url_filename(url) or url, "text": text})

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "base" and attrs.get("href"):
            self.base = urljoin(self.base, attrs["href"])
        elif tag == "a" and attrs.get("href"):
            self.current = self.add(attrs["href"], forced="download" in attrs)
        elif tag in ("video", "audio", "source", "img", "embed") and attrs.get("src"):
            self.add(attrs["src"], forced=tag in ("video", "audio"))

    def handle_data(self, data):
        if self.current is not None:
            self.current["text"] = (self.current["text"] + " " + data.strip()).strip()[:200]

    def handle_endtag(self, tag):
        if tag == "a":
            self.current = None


def grab_links(url):
    """List every downloadable link on a page (as sent by the server, before scripts run)."""
    with open_url(clean_url(url)) as response:
        if "html" not in (response.headers.get("Content-Type") or "").lower():
            return [{"url": response.url, "name": url_filename(response.url) or response.url, "text": "Direct file"}]
        body = response.read(8 * 1024 * 1024)
        charset = response.headers.get_content_charset()
        base = response.url
    if not charset:
        meta = re.search(rb"charset=[\"']?([\w-]+)", body[:4096], re.I)
        charset = meta[1].decode() if meta else "utf-8"
    try:
        text = body.decode(charset, "replace")
    except LookupError:
        text = body.decode("utf-8", "replace")
    parser = _Links(base)
    parser.feed(text)
    return list(parser.found.values())
