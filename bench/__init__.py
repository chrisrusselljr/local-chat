"""Measurements that use the real model or the real interface.

The model is shared with the app, so these wait until nobody has used it for a
while, and let go of it the moment somebody does.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.request

from localchat import config
from localchat.model import Cancel, Cancelled, Model

# Seconds without a reply in the app before a measurement may start.
QUIET = int(os.environ.get("QUIET", 90))


def attach() -> Model:
    model = Model()
    try:
        address = config.ADDRESS.read_text()
        with urllib.request.urlopen(f"{address}/api/state", timeout=5) as answer:
            ready = json.load(answer)["model"]["state"] == "ready"
    except OSError:
        ready = False
    if not ready:
        raise SystemExit("Open Local Chat first.")
    model._bring_up()
    return model


def _busy() -> bool:
    with urllib.request.urlopen(
        f"{config.ADDRESS.read_text()}/api/state", timeout=5
    ) as answer:
        return bool(json.load(answer)["active"])


def politely(action, quiet: list[float] = [time.monotonic()]):
    """Run `action(cancel)`; if the app needs the model, stop and start over later."""
    while True:
        while time.monotonic() - quiet[0] < QUIET or _busy():
            if _busy():
                quiet[0] = time.monotonic()
            time.sleep(1)
        cancel, done = Cancel(), threading.Event()

        def watch():
            while not done.wait(0.5):
                if _busy():
                    quiet[0] = time.monotonic()
                    return cancel.set()

        threading.Thread(target=watch, daemon=True).start()
        try:
            return action(cancel)
        except Cancelled:
            print("  the app is in use, waiting", flush=True)
        finally:
            done.set()
