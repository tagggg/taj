import argparse
import os
import shutil
import sys
import threading
import webbrowser
from pathlib import Path

PACKAGED = getattr(sys, "frozen", False)


def install_extension(data):
    """Give the browser a permanent copy; the packaged app unpacks to a temporary folder."""
    source = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent)) / "extension"
    if not PACKAGED:
        return source
    target = data / "extension"
    shutil.copytree(source, target, dirs_exist_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(prog="grabdeck")
    parser.add_argument("--data", type=Path, default=os.environ.get("GRABDECK_DATA") or Path.home() / ".grabdeck")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-window", action="store_true")
    options = parser.parse_args()
    data = Path(options.data)
    data.mkdir(parents=True, exist_ok=True)
    library = data / "video-library"
    if PACKAGED:  # there is no console, so keep messages in a file
        sys.stdout = sys.stderr = open(data / "log.txt", "a", encoding="utf-8", buffering=1)

    from . import server, updates
    port = options.port or server.PORT
    address = f"http://127.0.0.1:{port}/"
    # Take the port before touching saved data, so a second copy cannot corrupt it.
    try:
        web = server.create(None, port)
    except OSError:
        print("GrabDeck is already running. Opening its window.")
        webbrowser.open(address)
        return
    if PACKAGED:
        updates.activate(library)
    from . import video
    from .engine import Manager

    manager = Manager(data)
    web.RequestHandlerClass.manager = manager
    web.RequestHandlerClass.extension_folder = install_extension(data)

    def refresh():
        try:
            version = updates.fetch(library, video.version())
            if version:
                print("Video library", version, "is ready for the next start.")
        except Exception as error:  # offline is fine; the current library keeps working
            print("No video update:", error)

    if PACKAGED:
        threading.Thread(target=refresh, daemon=True).start()
    print(f"GrabDeck is running at {address}\nPress Ctrl+C here, or Quit in its window, to stop.")
    if not options.no_window:
        webbrowser.open(address)
    try:
        web.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        web.server_close()
        manager.close()


if __name__ == "__main__":
    main()
