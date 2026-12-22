"""Lets Claude (or any MCP client) talk to Local Chat over standard input/output.

This is a thin client of the running app, so every exchange appears there as a
normal chat, and edits or commands still wait for your approval in its window.
"""

from __future__ import annotations

import http.client
import json
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from . import config
from .store import plain_text

APP = "app.localchat.mac"
PROTOCOL = "2025-06-18"
START_SECONDS = 60
WAIT_SECONDS = 100  # Answer before clients give up on a slow tool call.

EFFORT = {"fast": "off", "balanced": "brief", "deep": "deep"}  # As the app names them.

TOOLS = [
    {
        "name": "ask_local_model",
        "description": (
            "Ask the private language model running on this Mac (through the "
            "Local Chat app) and return its answer. Use it when the user asks for the "
            "local model or local inference. You still see the prompt and the answer. "
            "It cannot see this conversation, so include all the context it needs. "
            "The exchange appears in the Local Chat app. Pass chat_id to follow up."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "chat_id": {
                    "type": "string",
                    "description": "Continue this earlier chat",
                },
                "folder": {
                    "type": "string",
                    "description": "Absolute path of a folder it may work in. The user "
                    "approves each edit and command in the app.",
                },
                "web": {
                    "type": "boolean",
                    "description": "Allow web and GitHub search. Default false.",
                },
                "effort": {
                    "type": "string",
                    "enum": list(EFFORT),
                    "description": "How long it thinks first. Default balanced.",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "check_local_reply",
        "description": "Get the reply to an ask_local_model call that was still running.",
        "inputSchema": {
            "type": "object",
            "properties": {"chat_id": {"type": "string"}},
            "required": ["chat_id"],
        },
    },
]


class Failure(Exception):
    """Something the calling model should be told."""


# -- Talking to the app --------------------------------------------------------


def request(method: str, path: str, body: dict | None = None) -> dict:
    try:
        address = config.ADDRESS.read_text().strip()
        connection = http.client.HTTPConnection(urlsplit(address).netloc, timeout=30)
        payload = None if body is None else json.dumps(body)
        connection.request(method, path, payload, {"Origin": address})
        response = connection.getresponse()
        data = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise ConnectionError from error
    if response.status != 200:
        raise Failure(data.get("error", "Local Chat refused the request."))
    return data


def ensure_running() -> None:
    """Open the app in the background if needed, and wait for its model."""
    deadline = time.monotonic() + START_SECONDS
    launched = False
    while time.monotonic() < deadline:
        try:
            model = request("GET", "/api/state")["model"]
            if model["state"] == "ready":
                return
            if model["state"] in ("error", "missing"):
                raise Failure(f"The local model is unavailable: {model['detail']}")
        except ConnectionError:
            if not launched:
                launched = True
                opened = subprocess.run(["open", "-g", "-b", APP], capture_output=True)
                if opened.returncode:
                    raise Failure("The Local Chat app is not installed.") from None
        time.sleep(0.3)
    raise Failure("The local model is still loading. Try again in a moment.")


def ask_local_model(
    prompt: str, chat_id: str = "", folder: str = "", web=None, effort: str = ""
) -> str:
    ensure_running()
    options = {}
    if folder:
        options["folder"] = folder
    if web is not None:
        options["web"] = web
    if effort:
        options["thinking"] = EFFORT.get(effort, "brief")
    if chat_id:
        if options:
            request("PATCH", f"/api/chats/{chat_id}", {"options": options})
    else:
        chat_id = request("POST", "/api/chats", {"thinking": "brief"} | options)["id"]
    request("POST", f"/api/chats/{chat_id}/messages", {"text": prompt})
    return check_local_reply(chat_id)


def check_local_reply(chat_id: str) -> str:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        chat = request("GET", f"/api/chats/{chat_id}")
        reply = chat["messages"][-1]
        waiting = any(part.get("status") == "waiting" for part in reply["parts"])
        if not chat["active"] or waiting or time.monotonic() > deadline:
            return _describe(chat_id, reply, chat["active"], waiting)
        time.sleep(0.2)


def _describe(chat_id: str, reply: dict, active: bool, waiting: bool) -> str:
    text, meta = plain_text(reply["parts"]), reply["meta"]
    if waiting:
        note = "Waiting for the user to approve a step in the Local Chat window."
    elif active:
        note = "Still working. Call check_local_reply for the rest."
    elif meta.get("status") == "error":
        raise Failure(meta["error"])
    else:
        note = "Stopped by the user." if meta.get("status") == "stopped" else ""
    return "\n\n".join(filter(None, [text, note, f"[chat_id: {chat_id}]"]))


# -- The protocol ----------------------------------------------------------------


def handle(method: str, params: dict) -> dict:
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", PROTOCOL),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "local-chat", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return _call(params.get("name"), params.get("arguments") or {})
    raise LookupError(method)


def _call(name: str, arguments: dict) -> dict:
    tools = {tool.__name__: tool for tool in (ask_local_model, check_local_reply)}
    try:
        _check(name, arguments)
        text, failed = tools[name](**arguments), False
    except Failure as error:
        text, failed = str(error), True
    except ConnectionError:
        text, failed = "Local Chat was closed. Try again to reopen it.", True
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def _check(name: str, arguments: dict) -> None:
    schema = next((t["inputSchema"] for t in TOOLS if t["name"] == name), None)
    if not schema:
        raise Failure(f"Unknown tool: {name}")
    if unknown := arguments.keys() - schema["properties"]:
        raise Failure(f"{name} has no option called {', '.join(sorted(unknown))}.")
    if missing := set(schema["required"]) - arguments.keys():
        raise Failure(f"{name} also needs: {', '.join(sorted(missing))}.")


def main() -> None:
    lock = threading.Lock()

    def answer(message: dict) -> None:
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        try:
            reply["result"] = handle(message["method"], message.get("params") or {})
        except LookupError as error:
            reply["error"] = {"code": -32601, "message": f"Unknown method: {error}"}
        with lock:
            print(json.dumps(reply), flush=True)

    workers = []
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        # Without an id it is a notification, which gets no answer.
        if isinstance(message, dict) and {"id", "method"} <= message.keys():
            workers.append(threading.Thread(target=answer, args=(message,)))
            workers[-1].start()
    for worker in workers:
        worker.join()


if __name__ == "__main__":
    main()
