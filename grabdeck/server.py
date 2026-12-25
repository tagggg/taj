"""Local web server: serves the window and takes commands from it and the extension."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import net

PORT = 17654
EXTENSION_ORIGIN = "chrome-extension://ncdbojfpjgakpejgpfbdfihfpbdkibml"  # fixed by "key" in manifest.json
WEB = Path(__file__).parent / "web"
MAX_BODY = 4 * 1024 * 1024


def reveal(path, select):
    """Open a file, or show it in the file manager."""
    if sys.platform == "win32":
        if select:
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", *(["-R"] if select else []), path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) if select else path])


class Handler(BaseHTTPRequestHandler):
    manager = None
    extension_folder = None

    def log_message(self, *args):
        pass

    def _trusted(self):
        """Only this app's window and our extension may talk to us, not other websites."""
        port = self.server.server_port
        hosts = (f"127.0.0.1:{port}", f"localhost:{port}")
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts:
            return False
        allowed = (EXTENSION_ORIGIN, *(f"http://{h}" for h in hosts))
        return origin in allowed or (origin is None and self.command == "GET")

    def _send(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._trusted():
            return self._send(403, {"error": "Not allowed."})
        if self.path == "/":
            return self._send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/state":
            return self._send(200, {**self.manager.snapshot(), "extension": str(self.extension_folder or "")})
        if self.path == "/api/ping":
            return self._send(200, {"app": "GrabDeck"})
        return self._send(404, {"error": "Not found."})

    def do_POST(self):
        if not self._trusted():
            return self._send(403, {"error": "Not allowed."})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= MAX_BODY:
                return self._send(413, {"error": "Request too large."})
            body = json.loads(self.rfile.read(length) or b"{}")
            self._send(200, self._command(self.path, body))
            if self.path == "/api/quit":
                threading.Thread(target=self.server.shutdown).start()
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self._send(400, {"error": str(error)})
        except OSError as error:
            self._send(502, {"error": self.manager._explain(error)})

    def _command(self, path, body):
        manager = self.manager
        if path == "/api/add":
            fields = ("kind", "quality", "later", "referer", "cookies", "filename", "check")
            return {"id": manager.add(body["url"], **{k: body[k] for k in fields if k in body})}
        if path == "/api/action":
            manager.action(body["id"], body["action"])
        elif path == "/api/settings":
            manager.update_settings(body)
        elif path == "/api/grab":
            return {"links": net.grab_links(body["url"])}
        elif path == "/api/open":
            with manager.lock:
                item = manager.items.get(body["id"])
                target = item["path"] if item and item["status"] == "done" else ""
            if not target or not os.path.exists(target):
                raise ValueError("That file was moved or deleted.")
            reveal(target, bool(body.get("folder")))
        elif path != "/api/quit":
            raise ValueError("Unknown command.")
        return {"ok": True}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two copies share the port.
    allow_reuse_address = sys.platform != "win32"


def create(manager, port=PORT):
    handler = type("BoundHandler", (Handler,), {"manager": manager})
    return Server(("127.0.0.1", port), handler)
