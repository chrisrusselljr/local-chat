"""The llama.cpp process and the small client that talks to it."""

from __future__ import annotations

import http.client
import json
import os
import secrets
import signal
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from . import config, hardware, library


class ModelError(Exception):
    """A model problem, worded for the person using the app."""


SMALL = 6e9  # Bytes. Models under this think in circles, so chats start on Fast.
SHORT_THOUGHT = 100  # In tokens.
THOUGHT_ROOM = 150  # What to add to `max_tokens` for it, and the words that end it.


def thinking_up_to(tokens: int, level: str = "none") -> dict:
    """Request settings that let the model think for so many tokens. Some models think
    whatever the level says. Cut to nothing, they start again and again and never
    answer, so there is always room for a short thought. If that runs out they need
    words to end on, or they write their control tokens into the answer."""
    return {
        "reasoning_effort": level,
        "reasoning_budget_tokens": max(tokens, SHORT_THOUGHT),
        "reasoning_budget_message": "\n\nThat is enough thinking. I will answer now.\n",
    }


NOT_RESPONDING = "The model is not responding. Try again."
# What talking to it can raise when it is gone, or cut off in the middle of a line.
UNREACHABLE = (OSError, http.client.HTTPException, ValueError)


class Cancelled(Exception):
    """The user pressed Stop."""


class Cancel:
    """A stop switch that also unblocks whatever is currently waiting."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._on_cancel = None

    def __bool__(self) -> bool:
        return self._event.is_set()

    def set(self) -> None:
        with self._lock:
            self._event.set()
            callback = self._on_cancel
        if callback:
            callback()

    def check(self) -> None:
        if self:
            raise Cancelled

    def wait(self, seconds: float) -> None:
        if self._event.wait(seconds):
            raise Cancelled

    def interrupts(self, callback) -> None:
        """Run `callback` on cancel; pass None once there is nothing to unblock."""
        with self._lock:
            self._on_cancel = callback
            already_cancelled = callback and self._event.is_set()
        if already_cancelled:
            callback()


class Model:
    """Starts llama-server when needed, reuses one that is already running."""

    def __init__(self) -> None:
        self.context = config.CONTEXT_TOKENS
        self.chats = config.SETTINGS.chats
        self.name = "Local model"
        self.vision = False
        self.small = False
        self._state = "starting"
        self._detail = ""
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._key = ""

    # -- Lifecycle ---------------------------------------------------------

    def start(self) -> None:
        threading.Thread(target=self._bring_up, daemon=True).start()

    def restart(self) -> None:
        with self._lock:
            if self._state == "starting":
                return
            self._state, self._detail = "starting", ""
        self.stop()  # Never leave a half-started one behind.
        self.start()

    def switch(self, model_id: str) -> None:
        """Load another model from the models folder."""
        if self._state == "starting":
            raise ModelError("A model is still loading. Try again in a moment.")
        if not self._process and self._state == "ready":
            raise ModelError(
                "The model was started by another program. Quit that, then retry."
            )
        try:
            self.name = library.choose(model_id).name
        except KeyError:
            raise ModelError("That model is no longer in the models folder.") from None
        self.restart()

    def stop(self) -> None:
        """Stop the server only if this app started it."""
        process, self._process = self._process, None
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()

    def status(self) -> dict:
        process = self._process
        if process and process.poll() is not None and self._state == "ready":
            self._state = "error"
            self._detail = _explain_exit(process.returncode)
        if self._state == "missing" and library.chosen():
            self.restart()  # One has just been added.
        return {
            "state": self._state,
            "detail": self._detail,
            "name": self.name,
            "context": self.context,
            "vision": self.vision,
            "small": self.small,
        }

    def asleep(self) -> bool:
        """Out of memory until the next request. Asking does not wake it."""
        try:
            return self._request("GET", "/props", timeout=5).get("is_sleeping", False)
        except (ModelError, OSError, http.client.HTTPException, ValueError):
            return False

    def _bring_up(self) -> None:
        try:
            self._key = _api_key()
            if not self._reachable():
                self._launch()
                self._wait_until_loaded()
            self._read_properties()
            self._state, self._detail = "ready", ""
        except _Missing as error:
            self._state, self._detail = "missing", str(error)
        except ModelError as error:
            self._state, self._detail = "error", str(error)
        except (OSError, http.client.HTTPException, ValueError, KeyError) as error:
            self._state, self._detail = "error", f"The model did not start: {error}"

    def _launch(self) -> None:
        weights = library.chosen()
        if not weights:
            raise _Missing("There is no model yet.")
        binary = hardware.find_server()
        if not binary:
            raise ModelError(
                "llama-server is not installed. Run “brew install llama.cpp”, then retry."
            )
        self.name = weights.name
        command = [binary, "--model", str(weights.path)]
        if weights.projector:
            command += ["--mmproj", str(weights.projector)]
            command += ["--image-max-tokens", "1024"]
        command += [
            *("--alias", config.MODEL_ALIAS),
            *("--host", "127.0.0.1", "--port", str(config.MODEL_PORT)),
            *("--api-key-file", str(config.API_KEY), "--cors-origins", "localhost"),
            *("--ctx-size", str(config.CONTEXT_TOKENS * self.chats)),
            *("--parallel", str(self.chats)),
            # While one chat reads, another one can write a word after each batch.
            *("--batch-size", "512", "--ubatch-size", str(config.SETTINGS.step)),
            *("--n-gpu-layers", "99", "--jinja"),
            *("--sleep-idle-seconds", str(config.IDLE_SLEEP_SECONDS)),
            *("--cache-ram", str(config.SETTINGS.cache_mib)),
        ]
        with config.MODEL_LOG.open("wb") as log:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )

    def _wait_until_loaded(self, timeout: float = 300) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            process = self._process
            if process is None:
                raise ModelError("The model was stopped while loading.")
            if process.poll() is not None:
                raise ModelError(_explain_exit(process.returncode))
            if self._reachable():
                return
            time.sleep(0.25)
        raise ModelError("The model is taking too long to load. Try again.")

    def _reachable(self) -> bool:
        """True when a loaded server answers here; an error if it is not ours."""
        try:
            health = self._request("GET", "/health", timeout=2)
            if health.get("status") != "ok":
                return False
            self._request("GET", "/v1/models", timeout=5)
            return True
        except ModelError as error:
            if isinstance(error, _Unauthorized):
                raise ModelError(
                    f"Another program is using port {config.MODEL_PORT}. "
                    "Quit it, then retry."
                ) from error
            return False
        except UNREACHABLE:
            return False

    def _read_properties(self) -> None:
        properties = self._request("GET", "/props", timeout=10)
        self.context = properties["default_generation_settings"]["n_ctx"]
        self.vision = bool(properties.get("modalities", {}).get("vision"))
        path = Path(properties["model_path"])
        self.name = library.display_name(path)
        self.small = path.exists() and path.stat().st_size < SMALL

    # -- Requests ----------------------------------------------------------

    def count_tokens(self, request: dict) -> int:
        """Exact prompt size, chat template and tool definitions included."""
        body = {key: request[key] for key in ("messages", "tools") if key in request}
        try:
            counted = self._request("POST", "/v1/chat/completions/input_tokens", body)
        except UNREACHABLE as error:
            raise ModelError(NOT_RESPONDING) from error
        return counted["input_tokens"]

    def complete(self, request: dict, cancel: Cancel) -> str:
        """A short, non-interactive completion (summaries, titles)."""
        text = []
        for chunk in self.stream(request, cancel):
            for choice in chunk.get("choices", []):
                text.append(choice["delta"].get("content") or "")
        return "".join(text).strip()

    def stream(self, request: dict, cancel: Cancel) -> Iterator[dict]:
        """Yield OpenAI-style chunks. Closing the socket stops generation at once."""
        body = {
            "model": config.MODEL_ALIAS,
            "stream": True,
            "return_progress": True,
            "stream_options": {"include_usage": True},
            **request,
        }
        connection = self._connect(timeout=600)
        try:
            connection.connect()
            sock = connection.sock
            cancel.interrupts(lambda: _shut_down(sock))
            connection.request(
                "POST", "/v1/chat/completions", json.dumps(body), self._headers()
            )
            response = connection.getresponse()
            if response.status != 200:
                raise _error_from(response.status, response.read())
            for line in response:
                if not line.startswith(b"data: "):
                    continue
                data = line[6:].strip()
                if data == b"[DONE]":
                    return
                chunk = json.loads(data)
                if "error" in chunk:
                    raise ModelError(
                        chunk["error"].get("message", "Generation failed.")
                    )
                yield chunk
            cancel.check()
            raise ModelError("The model stopped unexpectedly. Try again.")
        except UNREACHABLE as error:
            cancel.check()
            raise ModelError(NOT_RESPONDING) from error
        finally:
            cancel.interrupts(None)
            connection.close()

    def _request(self, method, path, body=None, *, timeout=60) -> dict:
        connection = self._connect(timeout)
        try:
            payload = None if body is None else json.dumps(body)
            connection.request(method, path, payload, self._headers())
            response = connection.getresponse()
            data = response.read()
            if response.status != 200:
                raise _error_from(response.status, data)
            return json.loads(data)
        finally:
            connection.close()

    def _connect(self, timeout) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(
            "127.0.0.1", config.MODEL_PORT, timeout=timeout
        )

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
        }


class _Unauthorized(ModelError):
    pass


class _Missing(ModelError):
    pass


def _error_from(status: int, body: bytes) -> ModelError:
    if status in (401, 403):
        return _Unauthorized("The model server rejected this app's key.")
    try:
        message = json.loads(body)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = f"The model returned an error ({status})."
    return ModelError(message)


def _shut_down(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass  # Already closed.


def _api_key() -> str:
    if not config.API_KEY.exists():
        descriptor = os.open(
            config.API_KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
        with os.fdopen(descriptor, "w") as file:
            file.write(secrets.token_urlsafe(32) + "\n")
    return config.API_KEY.read_text().strip()


def _explain_exit(code: int | None) -> str:
    try:
        tail = config.MODEL_LOG.read_text(errors="replace")[-6000:].lower()
    except OSError:
        tail = ""
    if "address already in use" in tail or "couldn't bind" in tail:
        return (
            f"Port {config.MODEL_PORT} is in use. Quit the other program, then retry."
        )
    if "insufficient memory" in tail or "failed to allocate" in tail:
        return "Not enough free memory for this model. Close some apps, then retry, or add a smaller one."
    if code is not None and code < 0:
        return f"The model was stopped ({signal.Signals(-code).name})."
    return "The model stopped unexpectedly. Retry, or check model.log for details."
