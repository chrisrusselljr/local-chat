"""Tools the model can call.

Each tool turns the model's arguments into an `Action`: what will happen, in
words and in detail, plus the function that does it. Nothing has happened until
`Action.run` is called, so anything that changes the Mac can be shown first.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..model import Cancel


MAX_READ_CHARS = 24_000


class ToolError(Exception):
    """A failure the model should read and react to."""


class TryLater(ToolError):
    """Nothing was wrong with the question, so asking it again is allowed."""


@dataclass
class Context:
    folder: Path | None
    cancel: Cancel
    on_output: Callable[[str], None] = lambda text: None
    on_status: Callable[[str], None] = lambda text: None  # Shown under the reply.
    plan: list[dict] = field(default_factory=list)
    seen: str = ""  # Everything the user and earlier tools said, to vet links.


@dataclass
class Action:
    title: str
    run: Callable[[], str]
    detail: str = ""
    needs_approval: bool = False


def unless_stopped(cancel: Cancel, work: Callable):
    """The result of `work`, but do not wait for a slow website after Stop."""
    ended, outcome = threading.Event(), {}

    def run() -> None:
        try:
            outcome["result"] = work()
        except Exception as error:
            outcome["error"] = error
        ended.set()

    threading.Thread(target=run, daemon=True).start()
    cancel.interrupts(ended.set)
    ended.wait()
    cancel.interrupts(None)
    cancel.check()
    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict
    prepare: Callable[..., Action]
    required: tuple[str, ...] = ()

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": list(self.required),
                },
            },
        }

    def action(self, context: Context, args: dict) -> Action:
        """Validate the model's arguments before anything sees them."""
        kinds = {"string": str, "integer": int, "array": list}
        for name in self.required:
            if name not in args:
                raise ToolError(f"Missing argument: {name}.")
        for name, value in args.items():
            if name not in self.parameters:
                raise ToolError(f"Unknown argument: {name}.")
            kind = self.parameters[name]["type"]
            if not isinstance(value, kinds[kind]) or isinstance(value, bool):
                raise ToolError(f"{name} must be a {kind}.")
        return self.prepare(context, **args)


def available(*, folder: Path | None, web: bool) -> dict[str, Tool]:
    from . import commands, files, github, plan, web as internet

    tools = []
    if folder:
        tools += [*files.TOOLS, *commands.TOOLS, *plan.TOOLS]
    if web:
        tools += internet.TOOLS
        if github.installed():
            tools += github.TOOLS
    return {tool.name: tool for tool in tools}


def clip(text: str, limit: int = 16000) -> str:
    """Keep the start and the end; say plainly that the middle is missing."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return (
        f"{text[:half]}\n\n[… {len(text) - 2 * half:,} characters omitted …]\n\n"
        f"{text[-half:]}"
    )


def numbered_lines(text: str, start: int, count: int = 600, *, name: str) -> str:
    """A readable slice of a file that says what it leaves out."""
    lines, start = text.splitlines(), max(1, start)
    if lines and start > len(lines):
        raise ToolError(f"{name} has only {len(lines)} lines.")
    shown, size = [], 0
    for number, line in enumerate(lines[start - 1 :][: max(1, count)], start):
        size += len(line) + 8
        if size > MAX_READ_CHARS and shown:
            break
        shown.append(f"{number}\t{line[:MAX_READ_CHARS]}")
    last = start + len(shown) - 1
    if last < len(lines):
        shown.append(f"[Lines {last + 1}–{len(lines)} not shown]")
    return "\n".join(shown) or "(empty file)"
