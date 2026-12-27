"""Runs replies: generate, use tools, repeat, and tell every viewer about it.

A `Reply` lives on its own thread, not on an HTTP request. Switching chats,
reloading the window or losing the connection never interrupts it; a viewer that
comes back gets a snapshot, then live events.

Events:
    snapshot  {message, title}   everything so far
    status    {text, progress}   what is happening before words appear
    part      {index, part}      a part was added or changed
    delta     {index, text}      more text for a part
    output    {index, text}      more live output from a running command
    plan      {plan}             the checklist changed: [{text, done}]
    title     {title}            the chat was named
    done      {message}          finished, stopped, or failed (see meta)
"""

from __future__ import annotations

import contextlib
import json
import queue
import threading
import time
import zlib
from collections import deque
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

from . import dictation, suggest
from .history import History, TooLong
from .model import THOUGHT_ROOM, Cancel, Cancelled, Model, ModelError, thinking_up_to
from .store import UNTITLED, NotFound, Store, close_open_tools, plain_text
from .tools import Action, Context, ToolError, TryLater, available, plan

# Said while the model is still writing a tool call, which can take a while.
PREPARING = {
    "edit_file": "Writing the change",
    "write_file": "Writing the file",
    "run_command": "Preparing a command",
    "make_plan": "Planning",
}
STUCK = 12  # So many calls in a row that fail, or are the same one or two.
# Text that repeats itself packs this small. Code and prose stay above 0.1.
REPEATS = 0.06
LIVE_OUTPUT_CHARS = 20_000
SAMPLING = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0}
# Reasoning level, and a limit in tokens because small models can think in circles.
EFFORT = {"off": ("none", 0), "brief": ("low", 1000), "deep": ("high", 6000)}
THINKING_SAMPLING = {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0}

DENIED = (
    "The user said no. Do not ask for this again or try another way around it. Say what "
    "you would have done and ask what they prefer."
)


class Busy(Exception):
    pass


class Setup(NamedTuple):
    """What a chat's options come down to."""

    folder: Path | None
    tools: dict
    history: History
    thinking: int  # Tokens it may think for.


HELLO = {"id": 1, "role": "user", "parts": [{"type": "text", "text": "Hi"}]}


class Engine:
    """Owns the replies in progress. The model can write a few at once; the
    others wait for a turn."""

    def __init__(self, store: Store, model: Model) -> None:
        self.store, self.model = store, model
        self.turn = threading.Semaphore(model.chats)
        self._chores: set[Cancel] = set()  # Background work, running or waiting.
        self._chore_lock = threading.Lock()  # One at a time.
        self._ahead = ("", Cancel())  # The opened chat that is being read.
        self._loaded = deque(maxlen=model.chats)  # The chats it read most recently.
        self._replies: dict[str, Reply] = {}
        self._lock = threading.RLock()
        self._closing = False

    def start(self, chat_id: str, continues: int = 0) -> Reply:
        """Answer the newest user message in a chat, or carry on with the answer."""
        with self._lock:
            if chat_id in self._replies:
                raise Busy("This chat is still replying. Stop it first.")
            reply = Reply(self, chat_id, continues)
            self._replies[chat_id] = reply
        threading.Thread(target=self._run, args=(reply,), daemon=True).start()
        return reply

    def send(self, chat_id: str, item: dict, when: str = "") -> dict:
        """Answer a message. If the chat is still replying, `when` puts it in the
        queue: “next” at the end, “first” at the front, cutting the reply short. Several
        that go first keep the order you sent them in, and are answered together."""
        with self._lock:
            reply = self._replies.get(chat_id)
            if not reply:
                return self._answer(chat_id, item)
            if not when:
                raise Busy("This chat is still replying. Stop it first.")
            waiting = self.store.chat(chat_id)["queue"]
            place = _hurried(waiting) if when == "first" else len(waiting)
            waiting.insert(place, item | {"hurry": when == "first"})
            self.store.update_chat(chat_id, queue=waiting)
            if when == "first":
                reply.give_way()
            return {"queue": waiting}

    def send_first(self, chat_id: str, item_id: str) -> dict:
        """A queued message cannot wait: cut the reply short and answer it."""
        with self._lock:
            item = self.unqueue(chat_id, item_id)
            return self.send(chat_id, item, "first") if item else {}

    def retry(self, chat_id: str) -> Reply:
        """Answer the last question again, in place of the last answer."""
        self.pause_chores()
        with self._lock:
            if chat_id in self._replies:
                raise Busy("This chat is still replying. Stop it first.")
            last = self.store.messages(chat_id)[-1]
            if last["role"] == "assistant":
                self.store.truncate(chat_id, last["id"])
            return self.start(chat_id, last["meta"].get("continues", 0))

    def unqueue(self, chat_id: str, item_id: str) -> dict | None:
        """Take a message out of the queue, unless its turn has just come."""
        with self._lock:
            waiting = self.store.chat(chat_id)["queue"]
            found = next((item for item in waiting if item["id"] == item_id), None)
            if found:
                waiting.remove(found)
                self.store.update_chat(chat_id, queue=waiting)
            return found

    def _answer(self, chat_id: str, *items: dict) -> dict:
        messages = []
        for item in items:
            if item.get("replace"):
                self.store.truncate(chat_id, item["replace"])
            messages.append(self.store.add_message(chat_id, "user", item["parts"]))
        *earlier, message = messages
        reply = self.start(chat_id).message
        return {"earlier": earlier, "message": message, "reply": reply}

    def _run(self, reply: Reply) -> None:
        following = None
        try:
            reply.run()
        finally:
            with self._lock:
                self._replies.pop(reply.chat_id, None)
                with contextlib.suppress(NotFound):
                    following = self._follow_up(reply)
            reply.finish(following)
        if not following:
            self._tidy(reply)

    def _follow_up(self, reply: Reply) -> dict | None:
        """Finish the job, then start on the queue. After a Stop or an error it waits
        for you instead."""
        waiting = self.store.chat(reply.chat_id)["queue"]
        meta = reply.message["meta"]
        done = meta.get("status") == "done"
        if done and self._is_unfinished(reply) and not self._closing:
            if reply.gives_way:
                meta["cut"] = True
            elif reply.cancel:
                return None
            else:
                meta["carried_on"] = True
            self.store.save_message(reply.message)
            if not reply.gives_way:
                times = meta.get("continues", 0) + 1
                following = self.start(reply.chat_id, times).message
                return {"earlier": [], "reply": following, "queue": waiting}
        if not waiting or self._closing or not (done or reply.gives_way):
            return None
        now = _hurried(waiting) or 1
        self.store.update_chat(reply.chat_id, queue=waiting[now:])
        return self._answer(reply.chat_id, *waiting[:now]) | {"queue": waiting[now:]}

    def _is_unfinished(self, reply: Reply) -> bool:
        """Whether to carry on. Stuck twice in a row, it needs you."""
        meta = reply.message["meta"]
        if meta["finish"] != "stuck" or not meta.get("continues"):
            return meta["finish"] != "stop"
        return self.store.messages(reply.chat_id)[-2]["meta"].get("finish") != "stuck"

    def _tidy(self, reply: Reply) -> None:
        """Shorten a long chat while nobody is waiting."""
        if reply.message["meta"].get("status") == "done":
            self._in_the_background(reply.chat_id, reply.history.tidy, Cancel())

    def read_ahead(self, chat_id: str, typing=False, options: dict | None = None):
        """You opened this chat: have the model read it before you write. After a
        restart, 20,000 tokens would keep you waiting for a minute. A sleeping model
        stays asleep until you are typing. Only the chat opened last is read.

        With `options` it is a new chat, not saved yet. If the model has read nothing so
        far, it reads the instructions, which would hold up the first answer."""
        asleep = self.model.asleep()
        if asleep and not typing:
            return
        being_read, cancel = self._ahead
        if chat_id == being_read and not cancel:
            return
        new = options is not None
        if new and self._loaded and not asleep:
            return
        cancel.set()
        if new:
            blank = {"options": options, "summary": "", "summary_through": 0}
            unsaved = SimpleNamespace(chat=lambda _: blank)
            load = self.prepare(chat_id, unsaved).history.load

            def work(_, cancel: Cancel) -> None:
                if self._loaded and not asleep:
                    raise Cancelled  # A chat was answered before this could start.
                load([HELLO], cancel)

        elif asleep or chat_id not in self._loaded:
            work = self.store.messages(chat_id) and self.prepare(chat_id).history.load
        else:
            work = None
        if work:
            cancel = Cancel()
            self._ahead = (chat_id, cancel)
            threading.Thread(
                target=self._in_the_background,
                args=(chat_id, work, cancel),
                daemon=True,
            ).start()

    def reading(self, chat_id: str = "") -> None:
        """The model has this chat in mind, or none after it was restarted."""
        with self._lock:
            if chat_id in self._loaded:
                self._loaded.remove(chat_id)
            if chat_id:
                self._loaded.append(chat_id)
            else:
                self._loaded.clear()

    @contextlib.contextmanager
    def _chore(self, cancel: Cancel) -> Iterator[None]:
        """Any message, from any chat, interrupts what is done in here."""
        with self._lock:
            self._chores.add(cancel)
        try:
            yield
        finally:
            with self._lock:
                self._chores.discard(cancel)

    def _in_the_background(self, chat_id: str, work, cancel: Cancel) -> None:
        """Do this once the chores before it are done, if the model is free."""
        with self._chore(cancel), self._chore_lock:
            try:
                cancel.check()
                while self.model.status()["state"] == "starting":
                    cancel.check()
                    time.sleep(0.2)
                if not self.turn.acquire(blocking=False):
                    return
                try:
                    work(self.store.messages(chat_id), cancel)
                    self.reading(chat_id)
                finally:
                    self.turn.release()
            except (Cancelled, ModelError, NotFound):
                pass  # It happens when the message is sent instead.
            finally:
                cancel.set()  # Over, so it can be asked for again.

    def reword(self, chat_id: str, words: str) -> str:
        """Make dictated words clear. They come back as they are if the model is busy,
        or if you send a message without waiting for this."""
        if self.model.status()["state"] != "ready" or not self.take_turn(timeout=1):
            return words
        cancel = Cancel()
        try:
            with self._chore(cancel):
                if not chat_id:
                    return dictation.reword_alone(self.model, words, cancel)
                history = self.prepare(chat_id).history
                messages = self.store.messages(chat_id)
                return dictation.reword(history, messages, words, cancel)
        except Cancelled:
            return words
        finally:
            self.turn.release()

    def suggest(self, chat_id: str) -> str:
        """What you may write next. Empty without a good guess, or when the model would
        have to read the chat again for it."""
        guesses = []

        def guess(messages: list, cancel: Cancel) -> None:
            finished = messages and messages[-1]["meta"].get("finish") == "stop"
            if finished and chat_id in self._loaded:
                history = self.prepare(chat_id).history
                guesses.append(suggest.suggest(history, messages, cancel))

        if chat_id in self._loaded and not self.model.asleep():
            self._in_the_background(chat_id, guess, Cancel())
        return guesses[0] if guesses else ""

    def prepare(self, chat_id: str, store: Store | None = None) -> Setup:
        store = store or self.store
        options = store.chat(chat_id)["options"]
        folder = Path(options["folder"]) if options.get("folder") else None
        if folder and not folder.is_dir():
            raise ModelError(f"The folder {folder} is gone. Choose another one.")
        tools = available(folder=folder, web=bool(options.get("web")))
        schemas = [tool.schema() for tool in tools.values()]
        effort, thinking = EFFORT[options.get("thinking", "off")]
        history = History(store, self.model, chat_id, schemas, effort)
        return Setup(folder, tools, history, thinking)

    def take_turn(self, timeout: float) -> bool:
        self._stop_chores()
        return self.turn.acquire(timeout=timeout)

    def _stop_chores(self) -> None:
        with self._lock:
            chores = list(self._chores)
        for cancel in chores:
            cancel.set()

    def pause_chores(self) -> None:
        """Return once nothing is being shortened, so messages can be replaced."""
        self._stop_chores()
        with self._chore_lock:
            pass

    def reply(self, chat_id: str) -> Reply | None:
        with self._lock:
            return self._replies.get(chat_id)

    def active(self) -> dict[str, str]:
        """Chat ids that are replying: “running”, or “waiting” for an answer."""
        with self._lock:
            return {chat_id: reply.state for chat_id, reply in self._replies.items()}

    def stop(self, chat_id: str) -> None:
        if reply := self.reply(chat_id):
            reply.stop()

    def stop_all(self, timeout: float = 5) -> None:
        with self._lock:
            self._closing = True
            replies = list(self._replies.values())
        for reply in replies:
            reply.stop()
        for reply in replies:
            reply.finished.wait(timeout)
        self.pause_chores()


def _hurried(waiting: list) -> int:
    """How many messages at the front of the queue could not wait."""
    return next((i for i, m in enumerate(waiting) if not m.get("hurry")), len(waiting))


class Reply:
    def __init__(self, engine: Engine, chat_id: str, continues: int = 0) -> None:
        self.engine, self.chat_id = engine, chat_id
        self.store, self.model = engine.store, engine.model
        self.cancel = Cancel()
        self.finished = threading.Event()
        self.state = "running"
        self.gives_way = False  # Cut short for the next message in the queue.
        self._plan = _unfinished_plan(self.store.messages(chat_id))
        meta: dict = {"status": "running"}
        if continues:
            meta["continues"] = continues
            if self._plan:
                meta["plan"] = [dict(step) for step in self._plan]
        self.message = self.store.add_message(chat_id, "assistant", [], meta)
        self.parts: list[dict] = self.message["parts"]
        self.history: History | None = None
        self._title = self.store.chat(chat_id)["title"]
        self._status: dict | None = None
        self._viewers: list[queue.SimpleQueue] = []
        self._lock = threading.Lock()
        self._decision = threading.Condition()
        self._decisions: dict[str, bool] = {}
        self._started = time.monotonic()
        self._stats = {"tokens": 0, "seconds": 0.0}
        self._already_read: set[tuple[str, str]] = set()

    # -- Viewers -----------------------------------------------------------

    def watch(self) -> queue.SimpleQueue:
        """Events from here on, starting with everything so far."""
        viewer: queue.SimpleQueue = queue.SimpleQueue()
        with self._lock:
            message = json.loads(json.dumps(self.message))
            viewer.put({"type": "snapshot", "message": message, "title": self._title})
            if self._status:
                viewer.put(self._status)
            if self.finished.is_set():
                viewer.put(None)
            else:
                self._viewers.append(viewer)
        return viewer

    def _tell(self, event: dict | None) -> None:
        for viewer in self._viewers:
            viewer.put(event)

    def _say(self, text: str, progress: float | None = None) -> None:
        with self._lock:
            self._status = {"type": "status", "text": text, "progress": progress}
            self._tell(self._status)

    def _add(self, part: dict) -> dict:
        with self._lock:
            self._status = None
            self.parts.append(part)
            self._tell({"type": "part", "index": len(self.parts) - 1, "part": {**part}})
        return part

    def _change(self, part: dict, **changes) -> None:
        with self._lock:
            part.update(changes)
            self._tell({"type": "part", "index": self._index(part), "part": {**part}})

    def _append(self, part: dict, text: str) -> None:
        with self._lock:
            part["text"] += text
            self._tell({"type": "delta", "index": self._index(part), "text": text})

    def _append_output(self, part: dict, text: str) -> None:
        with self._lock:
            part["result"] = (part.get("result", "") + text)[-LIVE_OUTPUT_CHARS:]
            self._tell({"type": "output", "index": self._index(part), "text": text})

    def _index(self, part: dict) -> int:
        return next(i for i, p in enumerate(self.parts) if p is part)

    # -- Control -----------------------------------------------------------

    def give_way(self) -> None:
        self.gives_way = True
        self._interrupt()

    def stop(self) -> None:
        self.gives_way = False
        self._interrupt()

    def _interrupt(self) -> None:
        self.cancel.set()
        with self._decision:
            self._decision.notify_all()

    def decide(self, call_id: str, allow: bool) -> None:
        with self._decision:
            self._decisions[call_id] = allow
            self._decision.notify_all()

    # -- The turn ----------------------------------------------------------

    def run(self) -> None:
        meta = self.message["meta"]
        try:
            meta["finish"] = self._converse()
            meta["status"] = "done"
        except Cancelled:
            meta["status"] = "stopped"
            if self.gives_way:
                meta["cut"] = True  # You still want an answer: see `to_model`.
        except ModelError as error:
            meta.update(status="error", error=str(error))
        except Exception as error:  # A bug must not leave the chat stuck.
            meta.update(status="error", error=f"Something went wrong: {error}")
        if self._stats["tokens"]:
            meta["speed"] = round(self._stats["tokens"] / self._stats["seconds"], 1)
        meta["seconds"] = round(time.monotonic() - self._started, 1)
        with self._lock:
            close_open_tools(self.parts)
        with contextlib.suppress(NotFound):  # The chat may just have been deleted.
            if self.store.chat(self.chat_id)["title"] == UNTITLED:
                self._set_title(_short(self._first_question()))
        self.store.save_message(self.message)

    def finish(self, following: dict | None = None) -> None:
        """Tell the viewers, and what the chat went on to answer next."""
        with self._lock:
            self.finished.set()
            self._status = None
            self._tell({"type": "done", "message": self.message, "next": following})
            self._tell(None)
            self._viewers.clear()

    @contextlib.contextmanager
    def _model_turn(self) -> Iterator[None]:
        """Hold the model for one step. Tools run, and wait for you, without it."""
        waited = False
        while not self.engine.take_turn(timeout=0.2):
            self.cancel.check()
            if not waited:
                self._say("Waiting for another chat to finish")
                waited = True
        try:
            while (status := self.model.status())["state"] == "starting":
                self.cancel.check()
                self._say("Loading the model")
                time.sleep(0.2)
            if status["state"] != "ready":
                raise ModelError(status["detail"])
            yield
        finally:
            self.engine.turn.release()

    def _converse(self) -> str:
        folder, tools, self.history, thinking = self.engine.prepare(self.chat_id)
        messages = self.store.messages(self.chat_id)[:-1] + [self.message]
        while True:
            with self._model_turn():
                self.engine.reading(self.chat_id)
                self._say("Thinking" if thinking else "Reading")
                try:
                    request = self.history.request(messages, self.cancel, self._say)
                except TooLong:
                    if not self.parts:
                        raise
                    return "full"  # Carrying on, it can summarise what it did so far.
                request.update(thinking_up_to(thinking, self.history.effort))
                if self.model.name.startswith("Qwen"):  # Others bring their own.
                    request.update(THINKING_SAMPLING if thinking else SAMPLING)
                finish, calls = self._generate(request)
                self._name_chat()
            if self.history.trimmed:
                self._already_read.clear()  # What it read may be gone. Let it look again.
            for call in calls:
                self._use_tool(tools, folder, call, messages)
                self.store.save_message(self.message)
            if finish == "length" and not calls and _repeats(self.parts):
                return "stuck"
            if not calls:
                return finish
            if self._is_stuck():
                return "stuck"

    def _is_stuck(self) -> bool:
        """Asking the same again is fine while the result changes, as with a log."""
        calls = [part for part in self.parts if part["type"] == "tool"][-STUCK:]
        failed = all(call["status"] in ("error", "denied") for call in calls)
        kinds = {(call["name"], call["args"], call["result"]) for call in calls}
        return len(calls) == STUCK and (failed or len(kinds) <= 2)

    def _generate(self, request: dict) -> tuple[str, list[dict]]:
        """Stream one model step into parts. Returns why it ended, and tool calls."""
        part, calls, finish = None, {}, "stop"
        part_started = time.monotonic()

        def close_part():
            if part and part["type"] == "thinking":
                seconds = round(time.monotonic() - part_started, 1)
                self._change(part, seconds=seconds)

        for chunk in self.model.stream(request, self.cancel):
            self._report_progress(chunk)
            if timings := chunk.get("timings"):
                self._stats["tokens"] += timings["predicted_n"]
                self._stats["seconds"] += timings["predicted_ms"] / 1000
                self.message["meta"]["context"] = (
                    timings["cache_n"] + timings["prompt_n"] + timings["predicted_n"]
                )
            for choice in chunk.get("choices", []):
                delta = choice["delta"]
                finish = choice.get("finish_reason") or finish
                for kind, key in (
                    ("thinking", "reasoning_content"),
                    ("text", "content"),
                ):
                    if not (text := delta.get(key)):
                        continue
                    if kind == "thinking" and self.history.effort == "none":
                        continue  # You asked for none, so do not show that it did.
                    if part is None or part["type"] != kind:
                        text = text.lstrip()
                        if not text:
                            continue
                        close_part()
                        part = self._add({"type": kind, "text": ""})
                        part_started = time.monotonic()
                    self._append(part, text)
                for piece in delta.get("tool_calls") or []:
                    if piece["index"] not in calls:
                        close_part()
                        part = None
                        calls[piece["index"]] = {"id": "", "name": "", "args": ""}
                        name = piece.get("function", {}).get("name")
                        self._say(PREPARING.get(name, "Looking things up"))
                    call, function = calls[piece["index"]], piece.get("function", {})
                    call["id"] += piece.get("id") or ""
                    call["name"] += function.get("name") or ""
                    call["args"] += function.get("arguments") or ""
        close_part()
        ordered = [calls[index] for index in sorted(calls)]
        for position, call in enumerate(ordered):
            call["step"] = position == 0
        return finish, ordered

    def _report_progress(self, chunk: dict) -> None:
        """Show reading progress, but only for prompts long enough to notice."""
        if progress := chunk.get("prompt_progress"):
            unread = progress["total"] - progress["cache"]
            if unread > 2000:
                done = (progress["processed"] - progress["cache"]) / unread
                self._say("Reading the conversation", round(done, 3))

    # -- Tools -------------------------------------------------------------

    def _use_tool(
        self, tools: dict, folder: Path | None, call: dict, messages: list
    ) -> None:
        self.cancel.check()
        part = self._add(
            {
                **call,
                "type": "tool",
                "title": call["name"].replace("_", " ").capitalize(),
                "status": "running",
                "result": "",
            }
        )
        context = Context(
            folder,
            self.cancel,
            on_output=lambda text: self._append_output(part, text),
            on_status=self._say,
            plan=self._plan,
            seen=_known_text(messages),
        )
        started = time.monotonic()
        try:
            action = self._prepare(tools, context, call)
            self._change(part, title=action.title, detail=action.detail)
            if action.needs_approval and not self._approved(part):
                self._change(part, status="denied", result=DENIED)
                return
            self._refuse_repeat(call, changes_things=action.needs_approval)
            started = time.monotonic()
            self._change(part, status="running")
            if action.needs_approval:
                self.store.save_message(self.message)  # It no longer waits for you.
            changes = {"status": "done", "result": action.run()}
            if call["name"] in plan.NAMES:
                self._show_plan()
        except ToolError as error:
            changes = {"status": "error", "result": str(error)}
            if isinstance(error, TryLater):
                self._already_read.discard((call["name"], call["args"]))
        except Cancelled:
            raise
        except OSError as error:
            changes = {"status": "error", "result": f"{error.strerror or error}."}
        except Exception as error:  # One bad call must not end a long job.
            changes = {"status": "error", "result": f"That did not work: {error}"}
        seconds = round(time.monotonic() - started, 1)
        self._change(part, seconds=seconds, **changes)

    @staticmethod
    def _prepare(tools: dict, context: Context, call: dict) -> Action:
        if call["name"] not in tools:
            raise ToolError(f"There is no tool called {call['name']}.")
        try:
            args = json.loads(call["args"] or "{}")
        except ValueError:
            args = None
        if not isinstance(args, dict):
            raise ToolError("The arguments were not valid JSON. Try again.")
        return tools[call["name"]].action(context, args)

    def _refuse_repeat(self, call: dict, changes_things: bool) -> None:
        """Small models can loop on the same look-up. Answer that instantly."""
        key = (call["name"], call["args"])
        if changes_things:
            self._already_read.clear()
        elif call["name"] in plan.NAMES:
            pass
        elif key in self._already_read:
            raise ToolError(
                "You already did exactly this and nothing has changed since. Use the "
                "earlier result, try something different, or answer now."
            )
        else:
            self._already_read.add(key)

    def _show_plan(self) -> None:
        with self._lock:
            self.message["meta"]["plan"] = [dict(step) for step in self._plan]
            self._tell({"type": "plan", "plan": self.message["meta"]["plan"]})

    def _approved(self, part: dict) -> bool:
        if self.store.chat(self.chat_id)["options"].get("auto"):
            return True
        self._decisions.clear()  # Every yes is for one step only.
        self.state = "waiting"
        self._change(part, status="waiting")
        self.store.save_message(self.message)
        try:
            with self._decision:
                self._decision.wait_for(
                    lambda: self.cancel or part["id"] in self._decisions
                )
            self.cancel.check()
            return self._decisions[part["id"]]
        finally:
            self.state = "running"

    # -- Naming ------------------------------------------------------------

    def _first_question(self) -> str:
        return plain_text(self.store.messages(self.chat_id)[0]["parts"]) or "Image"

    def _name_chat(self) -> None:
        """Title a new chat after its first step, so long jobs are named early."""
        if self.store.chat(self.chat_id)["title"] != UNTITLED:
            return
        question = self._first_question()
        try:
            title = self.model.complete(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": "Write a title of 2 to 5 words for a chat that "
                            "starts with the message below. Sentence case, no quotes, "
                            f"no full stop. Reply with the title only.\n\n{question[:2000]}",
                        }
                    ],
                    "max_tokens": 24 + THOUGHT_ROOM,
                    "temperature": 0.2,
                    **thinking_up_to(0),
                },
                self.cancel,
            )
        except ModelError:
            title = ""
        title = title.splitlines()[0].strip(" \"'.“”*#")[:60] if title else ""
        if self.store.chat(self.chat_id)["title"] == UNTITLED:  # You may have named it.
            self._set_title(title or _short(question))

    def _set_title(self, title: str) -> None:
        self.store.update_chat(self.chat_id, title=title)
        with self._lock:
            self._title = title
            self._tell({"type": "title", "title": title})


def _short(text: str, limit: int = 48) -> str:
    """The first words of a message, to stand in for a title."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[:limit].rsplit(" ", 1)[0] + "…"


def _unfinished_plan(messages: list) -> list[dict]:
    """From the reply before, so that the model can go on ticking it off."""
    replies = [message for message in messages if message["role"] == "assistant"]
    plan = replies[-1]["meta"].get("plan", []) if replies else []
    return [] if all(step["done"] for step in plan) else [dict(step) for step in plan]


def _repeats(parts: list) -> bool:
    """Whether an answer without an end says the same over and over, or nothing."""
    text = parts[-1]["text"][-32000:] if parts and parts[-1]["type"] == "text" else ""
    return len(zlib.compress(text.encode())) < REPEATS * len(text) or not text


def _known_text(messages: list) -> str:
    """What the user wrote and tools returned. Not the model's own words, which
    error messages repeat."""
    return "\n".join(
        part.get("result", "") if part["type"] == "tool" else part["text"]
        for message in messages
        for part in message["parts"]
        if (part["type"] == "tool" and part["status"] == "done")
        or (part["type"] == "text" and message["role"] == "user")
    )
