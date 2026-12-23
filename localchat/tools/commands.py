"""Run shell commands in the chat's folder, with live output.

Commands run as you, without a sandbox. That is why they ask first by default.
"""

from __future__ import annotations

import codecs
import contextlib
import functools
import os
import selectors
import shlex
import signal
import subprocess
import time

from . import Action, Context, Tool, ToolError, clip

DEFAULT_SECONDS = 120
MAX_SECONDS = 600
MAX_OUTPUT_CHARS = 400_000


def run_command(
    context: Context, command: str, timeout_seconds: int = DEFAULT_SECONDS
) -> Action:
    command = _without_cd(command.strip(), context.folder)
    if not command:
        raise ToolError("command must not be empty.")
    seconds = min(max(1, timeout_seconds), MAX_SECONDS)
    return Action(
        title=f"Run {_on_one_line(command)}",
        detail=command,
        needs_approval=True,
        run=lambda: _execute(context, command, seconds),
    )


def _without_cd(command: str, folder) -> str:
    """Models like to start with “cd <folder> &&”, which is already the case."""
    for path in (str(folder), shlex.quote(str(folder)), f'"{folder}"'):
        command = command.removeprefix(f"cd {path} && ")
    return command


def _on_one_line(command: str, limit: int = 80) -> str:
    line = " ".join(command.split())
    return line if len(line) <= limit else f"{line[:limit]}…"


def _execute(context: Context, command: str, seconds: int) -> str:
    started = time.monotonic()
    process = subprocess.Popen(
        ["/bin/zsh", "-c", command],
        cwd=context.folder,
        env={**os.environ, "PATH": login_path(), "PAGER": "cat", "GIT_PAGER": "cat"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    context.cancel.interrupts(lambda: _signal_group(process, signal.SIGTERM))
    try:
        output, problem = _collect(context, process, started + seconds)
    finally:
        context.cancel.interrupts(None)
        _end_group(process)
    context.cancel.check()
    if problem:
        problem = problem.format(seconds=seconds)
    elif process.returncode:
        problem = f"Exit code {process.returncode}"
    body = clip(output.strip()) or "(no output)"
    if problem:
        raise ToolError(f"{body}\n\n[{problem}]")
    return body


def _collect(context: Context, process, deadline: float) -> tuple[str, str]:
    """Stream output until the command ends, runs too long, or says too much."""
    decode = codecs.getincrementaldecoder("utf-8")("replace").decode
    chunks, size, closed = [], 0, False
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            context.cancel.check()  # Some commands ignore a polite request to end.
            if time.monotonic() > deadline:
                return "".join(chunks), "Stopped: it ran longer than {seconds} seconds"
            if closed:  # It can go on without a word, with its output in a file.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=0.2)
                    return "".join(chunks), ""
            elif selector.select(timeout=0.2):
                data = os.read(process.stdout.fileno(), 65536)
                closed = not data
                text = decode(data)
                chunks.append(text)
                size += len(text)
                context.on_output(text)
                if size > MAX_OUTPUT_CHARS:
                    return "".join(chunks), "Stopped: it printed too much output"
            elif process.poll() is not None:
                # Finished, but a background child still holds the pipe open.
                return "".join(chunks), ""


def _signal_group(process, signal_number) -> None:
    try:
        os.killpg(process.pid, signal_number)
    except (ProcessLookupError, PermissionError):
        pass


def _end_group(process) -> None:
    """Leave nothing running behind: ask politely, then insist."""
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    _signal_group(process, signal.SIGKILL)
    process.wait()
    process.stdout.close()


@functools.cache
def login_path() -> str:
    """The PATH from your shell; apps opened from the Dock get a bare one."""
    try:
        found = subprocess.run(
            ["/bin/zsh", "-lc", 'printf %s "$PATH"'],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        found = ""
    return found or f"/opt/homebrew/bin:{os.environ.get('PATH', '/usr/bin:/bin')}"


TOOLS = [
    Tool(
        "run_command",
        "Run a zsh command in the folder and return its output. "
        "Not interactive: no prompts, editors or servers that never exit. "
        "Never change a file's text with it: edit_file shows the person what changes.",
        {
            "command": {"type": "string"},
            "timeout_seconds": {
                "type": "integer",
                "description": f"Default {DEFAULT_SECONDS}, maximum {MAX_SECONDS}",
            },
        },
        run_command,
        required=("command",),
    )
]
