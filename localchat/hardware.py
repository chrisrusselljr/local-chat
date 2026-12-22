"""What this Mac can run. Asked before anyone downloads a model.

llama-server itself says whether it starts here and how much memory the graphics chip
may use, so the answer comes from the program that has to do the work.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from . import config

BUNDLED_SERVER = Path(__file__).parents[1] / "runtime/llama/llama-server"
SLOW = 8  # Tokens a second. Below this you wait for the words while reading.
OTHERS = "Ollama (ollama.com) can run small models without one."

# Writing speed is limited by how fast a chip reads memory, so what was measured on an
# M1 Max carries over in proportion. In GB/s, by generation: plain, Pro, Max, Ultra. For
# chips sold in two versions, the lower one.
MEASURED_ON = 400
BANDWIDTH = {
    1: {"": 68, "Pro": 200, "Max": 400, "Ultra": 800},
    2: {"": 100, "Pro": 200, "Max": 400, "Ultra": 800},
    3: {"": 100, "Pro": 150, "Max": 300, "Ultra": 800},
    4: {"": 120, "Pro": 273, "Max": 410},
    5: {"": 153, "Pro": 307, "Max": 460},
}


# -- The model server --------------------------------------------------------


def find_server() -> str | None:
    """The newest llama-server: the app's own, or one the user installed. So
    `brew upgrade llama.cpp` adds new models without waiting for a new app."""
    path = f"/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '')}"
    found = [str(BUNDLED_SERVER), shutil.which("llama-server", path=path)]
    found = [binary for binary in found if binary and os.path.exists(binary)]
    return max(found, key=_build) if len(found) > 1 else next(iter(found), None)


def _build(binary: str) -> int:
    """Its build number, or 0 when it does not even start."""
    text = _run(binary, "--version")
    number = re.search(r"build (\d+)", text) or re.search(r"version: (\d+)", text)
    return int(number[1]) if number else 0


def _run(*command: str) -> str:
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout + done.stderr if done.returncode == 0 else ""


# -- The check ---------------------------------------------------------------


class Check:
    """Runs in the background from the start: the first time, macOS inspects the program
    for up to ten seconds, and nobody should wait for that."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started = False
        self._done = threading.Event()
        self._problem = ""
        self._graphics = 0.0

    def start(self) -> None:
        with self._lock:
            started, self._started = self._started, True
        if not started:
            threading.Thread(target=self._look, daemon=True).start()

    def _look(self) -> None:
        try:
            binary = find_server()
            devices = _run(binary, "--list-devices") if binary else ""
            graphics = re.search(r"MTL\d+: .*?\((\d+) MiB", devices)
            if not binary:
                self._problem = (
                    "The program that runs models is missing. Install Local Chat again."
                )
            elif not devices:
                self._problem = (
                    "macOS did not let the program that runs models start. Install Local "
                    "Chat again. If that does not help, this Mac cannot run it."
                )
            elif not graphics or int(graphics[1]) == 0:
                self._problem = (
                    "This Mac has no graphics chip that can run models, which is usual in "
                    f"a virtual machine. {OTHERS}"
                )
            else:
                self._graphics = int(graphics[1]) * 2**20
        finally:
            self._done.set()

    def problem(self, wait: bool = False) -> str:
        """Why models cannot run here, or nothing. Without `wait`: as far as known."""
        if wait:
            self.start()
            self._done.wait(timeout=90)
        return self._problem if self._done.is_set() else ""

    def graphics_memory(self) -> float:
        """Bytes the graphics chip may use: as it says, or as macOS usually allows."""
        return 0 if config.PRETEND else self._graphics


check = Check()


def fits(size: float, memory_gb: float | None = None) -> bool:
    """Whether a model of so many bytes runs on this Mac, or on one with that memory."""
    gb = memory_gb or config.MEMORY_GB
    usual = gb * 2**30 * (2 / 3 if gb <= 36 else 3 / 4)
    limit = (not memory_gb and check.graphics_memory()) or usual
    return size + config.settings(gb).room <= limit


# -- Speed -------------------------------------------------------------------


@functools.cache
def chip() -> str:
    """“Apple M1 Max”, or nothing when it cannot be told."""
    return _run("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string").strip()


def estimate(measured: float) -> int | None:
    """Tokens a second here, from the speed measured on an M1 Max."""
    match = re.fullmatch(r"Apple M(\d+)(?: (Pro|Max|Ultra))?", chip())
    bandwidth = match and BANDWIDTH.get(int(match[1]), {}).get(match[2] or "")
    return round(measured * bandwidth / MEASURED_ON) if bandwidth else None
