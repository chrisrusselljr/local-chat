"""The local HTTP API and static files. Loopback only."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import mimetypes
import queue
import re
import subprocess
import sys
import threading
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import config, downloads, hardware, library
from .engine import EFFORT, Busy, Engine
from .model import Model, ModelError
from .store import NotFound, Store
from .tools import ToolError, web

WEB = Path(__file__).parent / "web"
MAX_BODY = 40_000_000
MAX_IMAGE_BYTES = 12_000_000
OPTIONS = {"folder": str, "web": bool, "thinking": str, "auto": bool}
IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';"
        " img-src 'self' blob: data:; frame-ancestors 'none'; base-uri 'none';"
        " form-action 'none'"
    ),
}


class BadRequest(ValueError):
    pass


class NotForAgents(Exception):
    """Only the person at the Mac may do or see this."""


class App:
    def __init__(self, store: Store, model: Model) -> None:
        self.store, self.model = store, model
        self.engine = Engine(store, model)
        self.downloads = downloads.Downloads()

    # Each method below answers one route. See ROUTES.

    def state(self, request) -> dict:
        return {
            "model": self.model.status(),
            "active": self.engine.active(),
            "search": config.SEARCH_KEY.exists(),
            "download": self.downloads.status(),
            "problem": hardware.check.problem(),
            "agents": config.AGENTS_SEE_ALL.exists(),
        }

    def set_agents(self, request) -> dict:
        """Whether AI apps may use every chat, or only those they started."""
        if request.body.get("all") is True:
            config.AGENTS_SEE_ALL.touch()
        else:
            config.AGENTS_SEE_ALL.unlink(missing_ok=True)
        return {}

    def check_agent(self, action, chat_id: str = "") -> None:
        """What an AI app may do. It can never approve a step, see a key or erase."""
        if action not in FOR_AGENTS:
            raise NotForAgents("Only the user can do this, in the Local Chat window.")
        if not chat_id:
            return
        chat = self.store.chat(chat_id, deleted=action is App.restore_chat)
        if chat["agent"]:
            return
        if not config.AGENTS_SEE_ALL.exists():
            raise NotForAgents(
                "This is the user's own chat. They can share their chats with AI apps "
                "from the ••• menu at the top of a chat in Local Chat."
            )
        if action is App.send and chat["options"].get("auto"):
            raise NotForAgents(
                "This chat acts without asking, so only the user can write in it."
            )

    def restart_model(self, request) -> dict:
        self.model.restart()
        self.engine.reading()
        return self.model.status()

    def models(self, request) -> dict:
        current = library.chosen()
        return {
            "models": [
                {**weights.summary(), "chosen": weights == current}
                for weights in library.installed()
            ]
        }

    def switch_model(self, request) -> dict:
        if "running" in self.engine.active().values():
            raise Busy("A reply is still running. Stop it, or wait, then switch.")
        self.model.switch(str(request.body.get("id", "")))
        self.engine.reading()
        return self.model.status()

    def suggested_models(self, request) -> dict:
        return {"models": downloads.suggestions()}

    def model_sizes(self, request) -> dict:
        found = downloads.choices(str(request.body.get("link", "")))
        usual = downloads.usual(found)
        return {
            "name": usual.name,
            "license": usual.license,
            "page": downloads.page(usual.repo),
            "sizes": [
                {"label": choice.label, "size": f"{choice.size / 1e9:.1f} GB"}
                | {"usual": choice is usual, "fits": hardware.fits(choice.size)}
                for choice in found
            ],
        }

    def download(self, request) -> dict:
        """Start one, or continue the last when no link is given."""
        if link := str(request.body.get("link", "")):
            found = downloads.choices(link)
            label = request.body.get("label")
            chosen = [choice for choice in found if choice.label == label]
            self.downloads.start(chosen[0] if chosen else downloads.usual(found))
        else:
            self.downloads.resume()
        return {"download": self.downloads.status()}

    def cancel_download(self, request) -> dict:
        self.downloads.cancel()
        return {"download": None}

    def show_models_folder(self, request) -> dict:
        subprocess.run(["open", str(config.MODELS)], check=False)
        return {}

    def save_search_key(self, request) -> dict:
        try:
            web.save_search_key(str(request.body.get("key", "")).strip())
        except ToolError as error:
            raise BadRequest(str(error)) from error
        return {}

    def chats(self, request) -> dict:
        chats = self.store.chats(request.query.get("q", "").strip())
        if request.agent and not config.AGENTS_SEE_ALL.exists():
            chats = [chat for chat in chats if chat["agent"]]
        return {"chats": chats}

    def shelf(self, request) -> dict:
        return {"chats": self.store.shelf()}

    def create_chat(self, request) -> dict:
        return self.store.create_chat(_options(request.body), request.agent)

    def chat(self, request, chat_id) -> dict:
        # In this order: a reply that ends in between still comes back whole.
        active = self.engine.reply(chat_id) is not None
        chat, messages = self.store.chat(chat_id), self.store.messages(chat_id)
        return {**chat, "messages": messages, "active": active}

    def read_ahead(self, request, chat_id) -> dict:
        typing = request.body.pop("typing", False) is True
        options = _options(request.body) if chat_id == "new" else None
        self.engine.read_ahead(chat_id, typing, options)
        return {}

    def update_chat(self, request, chat_id) -> dict:
        chat, body = self.store.chat(chat_id), request.body
        if "title" in body:
            title = str(body["title"]).strip()[:120]
            if not title:
                raise BadRequest("A title needs at least one character.")
            self.store.update_chat(chat_id, title=title)
        if "archived" in body:
            self.store.archive_chat(chat_id, body["archived"] is True)
        if "options" in body:
            changes = _options(body["options"])
            if request.agent and changes.get("auto"):
                raise NotForAgents("Only the user can let a chat act without asking.")
            folder = chat["options"].get("folder")
            if changes.get("folder", folder) != folder:
                changes = {"auto": False} | changes  # That was for the old folder.
            options = {**chat["options"], **changes}
            self.store.update_chat(chat_id, options=options)
        return self.store.chat(chat_id)

    def delete_chat(self, request, chat_id) -> dict:
        self.engine.stop(chat_id)
        self.store.delete_chat(chat_id)
        return {}

    def restore_chat(self, request, chat_id) -> dict:
        self.store.restore_chat(chat_id)
        return self.store.chat(chat_id)

    def erase_chat(self, request, chat_id) -> dict:
        self.store.erase_chat(chat_id)
        return {}

    def send(self, request, chat_id) -> dict:
        """Add a user message, optionally replacing one and all that followed. With
        `when`, it may wait for the reply in progress. See `Engine.send`."""
        self.store.chat(chat_id)
        when = request.body.get("when", "")
        if when not in ("", "next", "first"):
            raise BadRequest("A message can go next or first.")
        text = str(request.body.get("text", "")).strip()
        parts = [{"type": "image", "id": i} for i in request.body.get("images", [])]
        for part in parts:
            _image_path(part["id"])
        if text:
            parts.append({"type": "text", "text": text})
        if not parts:
            raise BadRequest("Write a message first.")
        item = {"id": uuid.uuid4().hex, "parts": parts}
        if replaced := request.body.get("replace"):
            item["replace"] = int(replaced)
        self.engine.pause_chores()
        self.store.archive_chat(chat_id, False)
        return self.engine.send(chat_id, item, when)

    def send_first(self, request, chat_id, item_id) -> dict:
        return self.engine.send_first(chat_id, item_id)

    def unqueue(self, request, chat_id, item_id) -> dict:
        """`item` is null when its turn had already come."""
        return {"item": self.engine.unqueue(chat_id, item_id)}

    def reword(self, request) -> dict:
        words = str(request.body.get("text", "")).strip()
        if not words:
            raise BadRequest("There is nothing to reword.")
        return {"text": self.engine.reword(str(request.body.get("chat", "")), words)}

    def suggest(self, request, chat_id) -> dict:
        return {"text": self.engine.suggest(chat_id)}

    def retry(self, request, chat_id) -> dict:
        if not self.store.messages(chat_id):
            raise BadRequest("There is nothing to retry.")
        self.store.archive_chat(chat_id, False)
        return {"reply": self.engine.retry(chat_id).message}

    def stop(self, request, chat_id) -> dict:
        self.engine.stop(chat_id)
        return {}

    def decide(self, request, chat_id) -> dict:
        reply = self.engine.reply(chat_id)
        if not reply:
            raise BadRequest("This request has already ended.")
        reply.decide(str(request.body.get("id")), request.body.get("allow") is True)
        return {}

    def upload(self, request) -> dict:
        kind, data = request.body.get("type"), request.body.get("data", "")
        if kind not in IMAGE_TYPES:
            raise BadRequest("Use a PNG, JPEG or GIF image.")
        try:
            image = base64.b64decode(data, validate=True)
        except (binascii.Error, TypeError, ValueError):
            raise BadRequest("That image could not be read.") from None
        if not 0 < len(image) <= MAX_IMAGE_BYTES:
            raise BadRequest("Images can be up to 12 MB.")
        name = f"{hashlib.sha256(image).hexdigest()[:32]}.{IMAGE_TYPES[kind]}"
        path = config.IMAGES / name
        if not path.exists():
            path.write_bytes(image)
        return {"id": name}


ROUTES = [
    ("GET", r"/api/state", App.state),
    ("POST", r"/api/model/restart", App.restart_model),
    ("GET", r"/api/models", App.models),
    ("PUT", r"/api/model", App.switch_model),
    ("POST", r"/api/models/show-folder", App.show_models_folder),
    ("GET", r"/api/models/suggested", App.suggested_models),
    ("POST", r"/api/models/sizes", App.model_sizes),
    ("POST", r"/api/download", App.download),
    ("DELETE", r"/api/download", App.cancel_download),
    ("PUT", r"/api/search-key", App.save_search_key),
    ("PUT", r"/api/agents", App.set_agents),
    ("POST", r"/api/images", App.upload),
    ("POST", r"/api/reword", App.reword),
    ("GET", r"/api/chats", App.chats),
    ("POST", r"/api/chats", App.create_chat),
    ("GET", r"/api/shelf", App.shelf),
    ("DELETE", r"/api/shelf/(\w[\w-]*)", App.erase_chat),
    ("GET", r"/api/chats/(\w[\w-]*)", App.chat),
    ("POST", r"/api/chats/(\w[\w-]*)/read-ahead", App.read_ahead),
    ("PATCH", r"/api/chats/(\w[\w-]*)", App.update_chat),
    ("DELETE", r"/api/chats/(\w[\w-]*)", App.delete_chat),
    ("POST", r"/api/chats/(\w[\w-]*)/restore", App.restore_chat),
    ("POST", r"/api/chats/(\w[\w-]*)/messages", App.send),
    ("POST", r"/api/chats/(\w[\w-]*)/queue/(\w+)/first", App.send_first),
    ("DELETE", r"/api/chats/(\w[\w-]*)/queue/(\w+)", App.unqueue),
    ("POST", r"/api/chats/(\w[\w-]*)/suggest", App.suggest),
    ("POST", r"/api/chats/(\w[\w-]*)/retry", App.retry),
    ("POST", r"/api/chats/(\w[\w-]*)/stop", App.stop),
    ("POST", r"/api/chats/(\w[\w-]*)/decide", App.decide),
]


FOR_AGENTS = {
    App.state,
    App.models,
    App.switch_model,
    App.chats,
    App.create_chat,
    App.chat,
    App.update_chat,
    App.delete_chat,
    App.restore_chat,
    App.send,
    App.stop,
    App.unqueue,
    App.upload,
}


def _options(values: dict) -> dict:
    """Validated chat options; unknown keys and wrong types are refused."""
    clean = {}
    for key, value in values.items():
        if key not in OPTIONS or not isinstance(value, OPTIONS[key]):
            raise BadRequest(f"Invalid option: {key}")
        clean[key] = value
    if clean.get("thinking", "off") not in EFFORT:
        raise BadRequest("Thinking can be off, brief or deep.")
    if folder := clean.get("folder"):
        path = Path(folder).expanduser()
        if not path.is_dir():
            raise BadRequest(f"There is no folder at {folder}.")
        clean["folder"] = str(path.resolve())
    return clean


def _image_path(name: str) -> Path:
    path = config.IMAGES / str(name)
    if not re.fullmatch(r"[0-9a-f]{32}\.(png|jpg|gif)", str(name)) or not path.exists():
        raise NotFound("That image is missing.")
    return path


class Handler(BaseHTTPRequestHandler):
    app: App
    protocol_version = "HTTP/1.1"
    body: dict
    query: dict
    agent = False  # Whether an AI app asks, through the MCP server.

    def handle_any(self) -> None:
        url = urlsplit(self.path)
        self.query = {key: values[0] for key, values in parse_qs(url.query).items()}
        try:
            if not self._is_local():
                # The unread body must not be taken for another request.
                self.close_connection = True
                return self._error(HTTPStatus.FORBIDDEN, "Open this from the app.")
            if self.command == "GET" and not url.path.startswith("/api/"):
                return self._file(unquote(url.path))
            self.body = self._read_body()
            self.agent = "X-Local-Chat-Agent" in self.headers
            if match := re.fullmatch(r"/api/chats/([\w-]+)/events", url.path):
                if self.agent:
                    self.app.check_agent(App.chat, match[1])
                return self._events(match[1])
            for method, pattern, action in ROUTES:
                match = re.fullmatch(pattern, url.path)
                if match and method == self.command:
                    if self.agent:
                        self.app.check_agent(action, *match.groups()[:1])
                    return self._json(action(self.app, self, *match.groups()))
            self._error(HTTPStatus.NOT_FOUND, "Not found.")
        except NotFound as error:
            self._error(HTTPStatus.NOT_FOUND, str(error))
        except NotForAgents as error:
            self._error(HTTPStatus.FORBIDDEN, str(error))
        except Busy as error:
            self._error(HTTPStatus.CONFLICT, str(error))
        except (
            BadRequest,
            ModelError,
            downloads.DownloadError,
            ValueError,
        ) as error:
            self._error(HTTPStatus.BAD_REQUEST, str(error))
        except ConnectionError:
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    def _is_local(self) -> bool:
        """Refuse other websites, including ones that rebind DNS to this Mac."""
        host = f"127.0.0.1:{self.server.server_port}"
        origin = self.headers.get("Origin")
        safe_origin = origin == f"http://{host}" or (
            origin is None and self.command == "GET"
        )
        return self.headers.get("Host") == host and safe_origin

    def _read_body(self) -> dict:
        if "Transfer-Encoding" in self.headers:
            self.close_connection = True
            raise BadRequest("Send a Content-Length.")
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self.close_connection = True
            raise BadRequest("That is too large to send.")
        body = json.loads(self.rfile.read(length)) if length else {}
        if not isinstance(body, dict):
            raise BadRequest("Expected a JSON object.")
        return body

    def _events(self, chat_id: str) -> None:
        """Server-sent events for the reply in progress; 204 when there is none."""
        reply = self.app.engine.reply(chat_id)
        if not reply:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self._headers("text/event-stream", None)
        events = reply.watch()
        while True:
            try:
                event = events.get(timeout=15)
            except queue.Empty:
                self.wfile.write(b": still here\n\n")
                continue
            if event is None:
                return
            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())

    def _file(self, path: str) -> None:
        if path.startswith("/images/"):
            file, cache = _image_path(path.removeprefix("/images/")), "max-age=31536000"
        else:
            file, cache = (
                WEB / (path.lstrip("/") or "index.html")
            ).resolve(), "no-cache"
            if not file.is_relative_to(WEB.resolve()) or not file.is_file():
                raise NotFound("Not found.")
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        self._send(HTTPStatus.OK, file.read_bytes(), kind, cache)

    def _json(self, data, status=HTTPStatus.OK) -> None:
        self._send(status, json.dumps(data).encode(), "application/json", "no-store")

    def _error(self, status: HTTPStatus, message: str) -> None:
        self._json({"error": message}, status)

    def _send(self, status, body: bytes, kind: str, cache: str) -> None:
        self.send_response(status)
        self.send_header("Cache-Control", cache)
        self._headers(kind, len(body))
        self.wfile.write(body)

    def _headers(self, kind: str, length: int | None) -> None:
        self.send_header("Content-Type", kind)
        if length is not None:
            self.send_header("Content-Length", str(length))
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.end_headers()

    def log_message(self, *args) -> None:
        """Never log: request lines can reveal what you search for."""


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        """Without looking up this Mac's name, which takes long on some networks."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address) -> None:
        """A closed window is not worth a traceback."""
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


def serve(app: App, port: int) -> Server:
    """Listen on `port`, or on any free one when it is taken."""
    handler = type("BoundHandler", (Handler,), {"app": app})
    try:
        server = Server(("127.0.0.1", port), handler)
    except OSError:
        server = Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
