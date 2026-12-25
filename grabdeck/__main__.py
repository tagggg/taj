import argparse
import os
import webbrowser
from pathlib import Path

from . import server
from .engine import Manager


def main():
    parser = argparse.ArgumentParser(prog="grabdeck")
    parser.add_argument("--data", default=os.environ.get("GRABDECK_DATA") or Path.home() / ".grabdeck")
    parser.add_argument("--port", type=int, default=server.PORT)
    parser.add_argument("--no-window", action="store_true")
    options = parser.parse_args()
    address = f"http://127.0.0.1:{options.port}/"

    # Take the port before touching saved data, so a second copy cannot corrupt it.
    try:
        web = server.create(None, options.port)
    except OSError:
        print("GrabDeck is already running. Opening its window.")
        webbrowser.open(address)
        return
    manager = Manager(options.data)
    web.RequestHandlerClass.manager = manager
    print(f"GrabDeck is running at {address}\nKeep this window open. Press Ctrl+C to quit.")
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
