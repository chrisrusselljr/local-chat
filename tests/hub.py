"""A small stand-in for Hugging Face."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch

from localchat import downloads
from localchat.server import Server

REVISION = "a" * 40


class Hub:
    """Serves `files` (path → bytes) as every repository but “owner/gone”."""

    def __init__(self, test, files: dict[str, bytes]) -> None:
        self.files = files
        self.ranges: list[str | None] = []  # Asked for, one per download request.
        self.drop_after = 0  # Bytes sent before the connection is lost, once.
        self.delay = 0.0  # Seconds between pieces.
        self.hold_at = 0  # Bytes sent before it waits for `go_on`.
        self.go_on = threading.Event()
        self.wrong_checksum = False
        handler = type("HubHandler", (_Handler,), {"hub": self})
        server = Server(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        test.addCleanup(server.server_close)
        test.addCleanup(server.shutdown)
        address = f"http://127.0.0.1:{server.server_port}"
        for name, value in {"HUB": address, "SPARE_DISK": 0}.items():
            patcher = patch.object(downloads, name, value)
            patcher.start()
            test.addCleanup(patcher.stop)

    def listing(self) -> list[dict]:
        def digest(data: bytes) -> str:
            return "0" * 64 if self.wrong_checksum else hashlib.sha256(data).hexdigest()

        return [
            {"path": path, "size": len(data), "lfs": {"oid": digest(data)}}
            for path, data in self.files.items()
        ]


class _Handler(BaseHTTPRequestHandler):
    hub: Hub

    def do_GET(self) -> None:
        if "owner/gone" in self.path:
            return self.send_error(401)
        if "/tree/" in self.path:
            return self._json(self.hub.listing())
        if self.path.startswith("/api/"):
            return self._json({"sha": REVISION, "cardData": {"license": "mit"}})
        data = self.hub.files[self.path.split(REVISION + "/")[1]]
        asked = self.headers.get("Range")
        self.hub.ranges.append(asked)
        start = int(asked[6:-1]) if asked else 0
        self.send_response(206 if asked else 200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        for at in range(start, len(data), 1000):
            if self.hub.drop_after and at >= self.hub.drop_after:
                self.hub.drop_after = 0
                self.close_connection = True
                return
            if self.hub.hold_at and at >= self.hub.hold_at:
                self.hub.go_on.wait(20)
            try:
                self.wfile.write(data[at : at + 1000])
            except OSError:
                return
            time.sleep(self.hub.delay)

    def _json(self, value) -> None:
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass
