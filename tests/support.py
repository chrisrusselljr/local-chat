"""Stand-ins for the model, so tests are fast and always give the same answer."""

from __future__ import annotations

import itertools
import json
import re
import tempfile
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from localchat import config, hardware, library
from localchat.engine import Engine
from localchat.store import Store

ids = itertools.count(1)


def say(text: str) -> list[dict]:
    """A model step that only writes text."""
    return [_chunk(content=word) for word in re.findall(r"\s*\S+", text)] + [
        _end("stop")
    ]


def cut(text: str) -> list[dict]:
    """A model step that reaches the length limit."""
    return say(text)[:-1] + [_end("length")]


def think(text: str) -> list[dict]:
    return [_chunk(reasoning_content=text)]


def call(*calls: tuple[str, dict], text: str = "") -> list[dict]:
    """A model step that calls tools: call(("read_file", {"path": "a"}))."""
    chunks = [_chunk(content=text)] if text else []
    for index, (name, args) in enumerate(calls):
        piece = {"index": index, "id": f"call-{next(ids)}", "function": {"name": name}}
        chunks.append(_chunk(tool_calls=[piece]))
        arguments = {"index": index, "function": {"arguments": json.dumps(args)}}
        chunks.append(_chunk(tool_calls=[arguments]))
    return chunks + [_end("tool_calls")]


def _chunk(**delta) -> dict:
    return {"choices": [{"delta": delta, "finish_reason": None}]}


def _end(reason: str) -> dict:
    timings = {"predicted_n": 10, "predicted_ms": 200, "cache_n": 5, "prompt_n": 20}
    return {"choices": [{"delta": {}, "finish_reason": reason}], "timings": timings}


def slowly(text: str):
    """About 250 small pieces a second, five times faster than the real model."""
    for start in range(0, len(text), 4):
        time.sleep(0.004)
        yield _chunk(content=text[start : start + 4])
    yield _end("stop")


def unfinished(text: str, more: str = ""):
    """A step that writes `text`, and then `more` over and over until it is stopped."""
    yield _chunk(content=text)
    while True:
        time.sleep(0.01)
        yield _chunk(content=more)


class FakeModel:
    """Plays back scripted steps and remembers what it was asked."""

    name = "Qwen Test"
    context = 65536
    chats = 1
    vision = True

    def __init__(self, *steps: list[dict]) -> None:
        self.steps = list(steps)
        self.requests: list[dict] = []
        self.summaries: list[str] = []
        self.asides: list[dict] = []  # Titles, summaries, rewording, reading ahead.
        self.hold: threading.Event | None = None  # Pauses each reply when set.
        self.error = ""
        self.warmed_up = 0
        self.guess = "NONE"  # What you may write next.
        self.sleeping = False
        self.small = False
        self.missing = False  # No model yet, until one lands in the folder.

    def status(self) -> dict:
        if self.missing and library.installed():
            self.missing = False
        state = "missing" if self.missing else "error" if self.error else "ready"
        return {
            "state": state,
            "detail": self.error,
            "name": self.name,
            "vision": self.vision,
            "context": self.context,
            "small": self.small,
        }

    def asleep(self) -> bool:
        return self.sleeping

    def stream(self, request: dict, cancel):
        self.requests.append(json.loads(json.dumps(request)))
        for chunk in self.steps.pop(0) if self.steps else say("Done."):
            while self.hold and not self.hold.wait(0.01):
                cancel.check()
            cancel.check()
            yield chunk

    def complete(self, request: dict, cancel) -> str:
        prompt = request["messages"][-1]["content"]
        self.asides.append(request)
        if "Write a title" in prompt:
            return '"A short title."'
        if "Dictated words:" in prompt:
            self.reworded = request
            return "Fix the failing test."
        if "Predict the message" in prompt:
            return self.guess
        if request["max_tokens"] == 1:
            self.warmed_up += 1
            return ""
        self.summaries.append(json.dumps(request))
        return f"Summary {len(self.summaries)}"

    def count_tokens(self, request: dict) -> int:
        return len(json.dumps(request)) // 4


class TestCase(unittest.TestCase):
    """Gives every test its own empty data folder and chat folder."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.folder = self.home / "project"
        self.folder.mkdir()
        real = config.HOME  # Every place in it, so that no test can reach your chats.
        for name, place in list(vars(config).items()):
            if isinstance(place, Path) and place.is_relative_to(real):
                moved = self.home / place.relative_to(real)
                patcher = patch.object(config, name, moved)
                patcher.start()
                self.addCleanup(patcher.stop)
        for folder in (config.MODELS, config.IMAGES, config.BACKUPS):
            folder.mkdir()
        fine = hardware.Check()  # A Mac that can run models, whatever this one is.
        fine._started = True
        fine._done.set()
        patcher = patch.object(hardware, "check", fine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def engine(self, *steps, **options) -> tuple[Engine, str]:
        """An engine whose model follows `steps`, and a chat with `options`."""
        store = Store(self.home / "chats.sqlite")
        self.addCleanup(store.close)
        engine = Engine(store, FakeModel(*steps))
        self.addCleanup(engine.stop_all)
        return engine, store.create_chat(options)["id"]

    def settle(self, engine) -> None:
        for _ in range(500):
            if not engine.active():
                return
            time.sleep(0.01)
        self.fail("Still replying.")

    def ask(self, engine: Engine, chat_id: str, text: str = "Hi", decide=None) -> dict:
        """Send a message, answer any permission question, return the reply."""
        engine.store.add_message(chat_id, "user", [{"type": "text", "text": text}])
        reply = engine.start(chat_id)
        self.events = []
        for event in iter(reply.watch().get, None):
            self.events.append(event)
            # The question can already be in the first snapshot.
            parts = event.get("message", {}).get("parts") or [event.get("part", {})]
            for part in parts:
                if part.get("status") == "waiting" and decide is not None:
                    reply.decide(part["id"], decide)
        return self.events[-1]["message"]


def tools_in(message: dict) -> list[dict]:
    return [part for part in message["parts"] if part["type"] == "tool"]
