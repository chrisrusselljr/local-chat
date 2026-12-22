"""`python3 -m localchat` runs the app's local server.

The Mac app starts this and reads the first line of output, a JSON object with
the address. When the app goes away, stdin closes and everything here stops.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading

from . import config
from .model import Model
from .server import App, serve
from .store import Store


def main() -> None:
    parser = argparse.ArgumentParser(prog="localchat", description=__doc__)
    parser.add_argument("--port", type=int, default=config.APP_PORT)
    parser.add_argument(
        "--attached", action="store_true", help="stop when stdin closes"
    )
    options = parser.parse_args()

    config.prepare()
    store = Store(config.DATABASE)
    in_use = store.purge()
    for image in config.IMAGES.iterdir():
        if image.name not in in_use:
            image.unlink()
    store.mark_interrupted()

    model = Model()
    app = App(store, model)
    model.start()
    server = serve(app, options.port)
    address = f"http://127.0.0.1:{server.server_port}"
    config.ADDRESS.write_text(address)
    print(json.dumps({"url": address}), flush=True)

    done = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda *_: done.set())
    if options.attached:
        threading.Thread(
            target=lambda: (sys.stdin.read(), done.set()), daemon=True
        ).start()
    done.wait()
    app.engine.stop_all()
    model.stop()
    store.close()


if __name__ == "__main__":
    main()
