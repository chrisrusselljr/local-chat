"""Get models from Hugging Face, without an account.

One download runs at a time. It continues where it stopped after a lost connection
or a quit, and every file is checked against its published checksum before use.

    python3 -m localchat.downloads                          what suits this Mac
    python3 -m localchat.downloads unsloth/Qwen3.5-4B-GGUF  download it
"""

from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from . import config, hardware, library

HUB = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
USER_AGENT = "LocalChat/1.0"
CHUNK = 1 << 20
TRIES = 6  # In a row without receiving anything.
SPARE_DISK = 5e9  # Left free, as macOS needs room to work.
NETWORK = (OSError, http.client.HTTPException)


@dataclass(frozen=True)
class Suggestion:
    name: str
    link: str
    size: float  # GB, with its vision file.
    speed: float  # Tokens a second on an M1 Max, from bench/models.py.
    detail: str


QWEN = "OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF"
INKLING = "AtomicChat/Inkling-2-Mini-Uncensored-GGUF"
# Best first. All of them were tested with this app.
SUGGESTIONS = [
    Suggestion("Qwen4 35B Uncensored", QWEN, 36.9, 39, "The most capable, and quick"),
    Suggestion(
        "Inkling 2 Mini Uncensored",
        f"{INKLING}/blob/main/Inkling-2-Mini-Uncensored-AD-Q4_K.gguf",
        17.2,
        22,
        "Capable, and half the size",
    ),
    Suggestion(
        "Inkling 2 Mini Uncensored, compact",
        f"{INKLING}/blob/main/Inkling-2-Mini-Uncensored-AD-IQ2_M.gguf",
        9.3,
        22,
        "Fits in less memory",
    ),
]
# For Macs that cannot run those well, and for people who want to start at once.
SMALL = Suggestion(
    "Qwen3.5 4B",
    "unsloth/Qwen3.5-4B-GGUF",
    3.4,
    55,
    "Quick to get, for simple tasks. Not uncensored",
)


class DownloadError(Exception):
    """A download problem, worded for the person using the app."""


class _Stopped(Exception):
    pass


@dataclass(frozen=True)
class File:
    path: str  # In the repository.
    size: int
    sha256: str


@dataclass(frozen=True)
class Choice:
    """One size of a model: its file, or files, and the one that lets it see."""

    repo: str
    revision: str
    label: str
    files: tuple[File, ...]
    license: str = ""  # As its page says, such as “apache-2.0”.

    @property
    def size(self) -> int:
        return sum(file.size for file in self.files)

    @property
    def name(self) -> str:
        return library.display_name(Path(self.files[0].path))

    def target(self, file: File) -> Path:
        return config.MODELS / self.repo / PurePosixPath(file.path).name


# -- What to download --------------------------------------------------------


def suggestions() -> list[dict]:
    """What the app proposes, with the best one for this Mac marked, and what to expect.
    The first is what someone with a new app downloads, so it has to work well."""
    good = [
        entry
        for entry in SUGGESTIONS
        if hardware.fits(entry.size * 1e9) and not _slow(entry)
    ]
    best = good[0] if good else SMALL
    shown = [*SUGGESTIONS, SMALL] if good else [SMALL, *SUGGESTIONS]
    return [
        {
            "name": entry.name,
            "link": entry.link,
            "size": f"{entry.size} GB",
            "detail": entry.detail,
            "fits": hardware.fits(entry.size * 1e9),
            "warning": _warning(entry),
            "license": "apache-2.0",  # All of them, and the models they are based on.
            "page": page(entry.link),
            "best": entry is best,
        }
        for entry in shown
    ]


def page(link: str) -> str:
    return f"{HUB}/{_parse(link)[0]}"


def _slow(entry: Suggestion) -> bool:
    expected = hardware.estimate(entry.speed)
    return expected is not None and expected < hardware.SLOW


def _warning(entry: Suggestion) -> str:
    if not hardware.fits(entry.size * 1e9):
        sizes = (16, 24, 32, 48, 64, 96, 128)
        size = next(gb for gb in sizes if hardware.fits(entry.size * 1e9, gb))
        return f"Needs a Mac with {size} GB of memory"
    if _slow(entry):
        words = max(1, round(hardware.estimate(entry.speed) * 0.75))
        return f"Slow on this Mac: about {words} words a second"
    return ""


def choices(link: str) -> list[Choice]:
    """The sizes on a model's page, smallest first."""
    repo, wanted = _parse(link)
    info = _ask(f"/api/models/{repo}")
    revision = info["sha"]
    card = info.get("cardData") or {}
    terms = str(card.get("license_name") or card.get("license") or "")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise DownloadError("Hugging Face returned something unexpected.")
    listing = _ask(f"/api/models/{repo}/tree/{revision}?recursive=true")
    files = [
        File(entry["path"], entry["size"], entry["lfs"]["oid"])
        for entry in listing
        if entry["path"].endswith(".gguf") and "lfs" in entry
    ]
    eyes = [f for f in files if _name(f).startswith("mmproj")]
    eyes = sorted(eyes, key=lambda f: ("-BF16" not in f.path, f.size))[:1]
    groups: dict[str, list[File]] = {}
    for file in sorted(files, key=lambda f: (f.path.count("/"), f.path)):
        if library.is_model(_name(file)):
            groups.setdefault(library.SHARD.sub("", file.path[:-5]), []).append(file)
    found: dict[str, Choice] = {}
    for stem, parts in groups.items():
        kind = library.FORMAT.search(stem)
        label = kind[0].lstrip("-_.") if kind else PurePosixPath(stem).name
        files = (*parts, *eyes)
        found.setdefault(label, Choice(repo, revision, label, files, terms))
        if wanted and any(file.path == wanted for file in parts):
            return [Choice(repo, revision, label, files, terms)]
    if not found or wanted:
        raise DownloadError(
            "There is no GGUF model on that page. Look for one with “GGUF” in its name."
        )
    return sorted(found.values(), key=lambda choice: choice.size)


def usual(found: list[Choice]) -> Choice:
    """The size most people want, if it fits: Q4, about a quarter of the original's."""
    good = [choice for choice in found if hardware.fits(choice.size)] or found[:1]
    for pattern in (r"Q4_K_M$", r"Q4_K$", r"MXFP4", r"Q4"):
        for choice in good:
            if re.search(pattern, choice.label, re.I):
                return choice
    return good[-1]


def _parse(link: str) -> tuple[str, str]:
    """“owner/name”, or a web address, to the repository and maybe one file."""
    text = re.sub(r"^(https?://)?(www\.)?(huggingface\.co|hf\.co)/", "", link.strip())
    text = urllib.parse.unquote(re.split(r"[?#]", text)[0]).strip("/")
    match = re.fullmatch(
        r"(\w[\w.-]*/\w[\w.-]*)(?:/(?:tree|blob|resolve)/[^/]+(?:/(.+))?)?", text, re.A
    )
    if not match or ".." in text:
        raise DownloadError(
            "Paste the address of a model’s page on huggingface.co, or its name, like "
            "“unsloth/Qwen3.5-4B-GGUF”."
        )
    file = match[2] or ""
    return match[1], file if file.endswith(".gguf") else ""


def _name(file: File) -> str:
    return PurePosixPath(file.path).name


def _ask(path: str):
    try:
        with _open(HUB + path) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise _refusal(error) from error
    except (*NETWORK, ValueError) as error:
        raise DownloadError(
            "Hugging Face is not answering. Is the Mac online?"
        ) from error


def _open(url: str, start: int = 0):
    headers = {"User-Agent": USER_AGENT}
    if start:
        headers["Range"] = f"bytes={start}-"
    return urllib.request.urlopen(
        urllib.request.Request(url, headers=headers), timeout=30
    )


def _refusal(error: urllib.error.HTTPError) -> DownloadError:
    if error.code in (401, 403, 404):  # It says 401 for a page that does not exist.
        return DownloadError(
            "That page does not exist, or its owner asks people to sign in first. "
            "Try another model."
        )
    if error.code == 429:
        return DownloadError("Hugging Face asks to wait. Try again in a few minutes.")
    return DownloadError(f"Hugging Face answered with an error ({error.code}).")


# -- Downloading -------------------------------------------------------------


class Downloads:
    """The one download, which outlives the window that started it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._choice = _unfinished()
        self._state = "paused" if self._choice else "none"
        self._detail = ""
        self._received = self._on_disk() if self._choice else 0

    def status(self) -> dict | None:
        """None when there is nothing to show."""
        choice = self._choice
        if not choice or self._state == "none":
            return None
        return {
            "state": self._state,  # downloading, paused, failed or done
            "detail": self._detail,
            "name": choice.name,
            "received": self._received,
            "size": choice.size,
            "id": f"{choice.repo}/{_name(choice.files[0])}",
        }

    def start(self, choice: Choice) -> None:
        if problem := hardware.check.problem(wait=True):
            raise DownloadError(problem)
        if not hardware.fits(choice.size):
            raise DownloadError(
                f"{choice.name} needs {choice.size / 1e9:.0f} GB of memory and room to "
                "work, which is too much for this Mac. Choose a smaller one."
            )
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise DownloadError("Another model is downloading. Wait, or cancel it.")
            missing = choice.size - self._on_disk(choice)
            free = shutil.disk_usage(config.MODELS).free
            if missing + SPARE_DISK > free:
                raise DownloadError(
                    f"This needs {(missing + SPARE_DISK) / 1e9:.0f} GB of free space, and "
                    f"{free / 1e9:.0f} GB is free. Choose a smaller one, or make room."
                )
            claim = _claim()
            config.DOWNLOAD.write_text(json.dumps(asdict(choice)))
            self._choice, self._received = choice, choice.size - missing
            self._state, self._detail = "downloading", ""
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, args=(choice, claim), daemon=True
            )
            self._thread.start()

    def resume(self) -> None:
        if self._choice and self._state in ("paused", "failed"):
            self.start(self._choice)

    def cancel(self) -> None:
        """Stop, and remove what was downloaded so far. A finished model stays."""
        self.pause()
        with self._lock:
            if self._choice and self._state != "done":
                _remove(self._choice)
            config.DOWNLOAD.unlink(missing_ok=True)
            self._state = "none"

    def pause(self, wait: float = 40) -> None:
        """Stop, but keep what there is, to continue later. A silent connection takes
        up to half a minute to give up."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=wait)

    def wait(self) -> None:
        while self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.5)

    def _on_disk(self, choice: Choice | None = None) -> int:
        choice = choice or self._choice
        return sum(_have(choice.target(file), file.size) for file in choice.files)

    def _run(self, choice: Choice, claim) -> None:
        with claim:
            self._get(choice)

    def _get(self, choice: Choice) -> None:
        try:
            # The file that makes it a model comes last, so a part is never loaded.
            for file in reversed(choice.files):
                self._fetch(choice, file)
            config.DOWNLOAD.unlink(missing_ok=True)
            self._state = "done"
        except _Stopped:
            self._state = "paused"
        except DownloadError as error:
            self._state, self._detail = "failed", str(error)
        except OSError as error:
            reason = error.strerror or "unknown error"
            self._state, self._detail = "failed", f"Could not save the file: {reason}."

    def _fetch(self, choice: Choice, file: File) -> None:
        target = choice.target(file)
        if target.exists() and target.stat().st_size == file.size:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        part, url = _part(target), _address(choice, file)
        digest = _digest(part, self._stop)
        failures = 0
        while (have := _have(target, file.size)) < file.size:
            self._received = self._on_disk()
            try:
                self._receive(url, part, have, file.size, digest)
            except urllib.error.HTTPError as error:
                if error.code < 500 and error.code != 429:
                    raise _refusal(error) from error
            except NETWORK as error:
                if isinstance(error, OSError) and error.errno in (13, 28, 30):
                    raise  # The disk, not the network.
            failures = 0 if _have(target, file.size) > have else failures + 1
            if failures == TRIES:
                raise DownloadError(
                    "The connection was lost. Continue when it is back."
                )
            if failures and self._stop.wait(2**failures / 2):
                raise _Stopped
        if digest.hexdigest() != file.sha256:
            part.unlink()
            raise DownloadError("The file arrived damaged and was removed. Try again.")
        part.replace(target)

    def _receive(self, url: str, part: Path, have: int, size: int, digest) -> None:
        with _open(url, have) as response:
            if have and response.status != 206:
                raise DownloadError(
                    "This server cannot continue a download. Cancel, then start again."
                )
            with part.open("ab") as out:
                while have < size and (data := response.read1(min(CHUNK, size - have))):
                    out.write(data)
                    digest.update(data)
                    have += len(data)
                    self._received += len(data)
                    if self._stop.is_set():
                        raise _Stopped


def _address(choice: Choice, file: File) -> str:
    path = urllib.parse.quote(file.path)
    return f"{HUB}/{choice.repo}/resolve/{choice.revision}/{path}"


def _part(target: Path) -> Path:
    return target.with_name(target.name + ".part")


def _remove(choice: Choice) -> None:
    """Everything of an unfinished model, but nothing another model there uses."""
    folder = config.MODELS / choice.repo
    had_it = choice.target(choice.files[0]).exists()  # It comes last, so it is older.
    shared = any(model.path.parent == folder for model in library.installed())
    for file in choice.files:
        target = choice.target(file)
        _part(target).unlink(missing_ok=True)
        if not had_it and not (shared and target.name.startswith("mmproj")):
            target.unlink(missing_ok=True)
    for empty in (folder, folder.parent):
        if empty.is_dir() and not any(empty.iterdir()):
            empty.rmdir()


def _have(target: Path, size: int) -> int:
    """How much of a file is here already."""
    if target.exists() and target.stat().st_size == size:
        return size  # Another size is an older version.
    part = _part(target)
    return min(part.stat().st_size, size) if part.exists() else 0


def _claim():
    """Keeps the app and the Terminal command from writing the same file at once."""
    file = config.DOWNLOAD.with_suffix(".lock").open("w")
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        file.close()
        raise DownloadError(
            "Another copy of Local Chat is downloading a model. Wait until it is done."
        ) from None
    return file


def _digest(part: Path, stop: threading.Event):
    """The checksum so far. It grows with the file, so there is no wait at the end."""
    digest = hashlib.sha256()
    if not part.exists():
        return digest
    with part.open("rb") as file:
        while data := file.read(CHUNK * 8):
            digest.update(data)
            if stop.is_set():
                raise _Stopped
    return digest


def _unfinished() -> Choice | None:
    try:
        saved = json.loads(config.DOWNLOAD.read_text())
        saved["files"] = tuple(File(**file) for file in saved["files"])
        return Choice(**saved)
    except (OSError, ValueError, KeyError, TypeError):
        return None


# -- From the terminal -------------------------------------------------------


def main() -> None:
    config.prepare()
    hardware.check.start()
    if problem := hardware.check.problem(wait=True):
        sys.exit(problem)
    wanted = " ".join(sys.argv[1:])
    if not wanted:
        for entry in suggestions():
            note = "best for this Mac" if entry["best"] else entry["warning"]
            print(f"{entry['name']}, {entry['size']}" + (f" ({note})" if note else ""))
            print(f"  {entry['link']}\n")
        print("To download one, add its name or link to this command.")
        return
    downloads = Downloads()
    try:
        links = {entry.name.lower(): entry.link for entry in (*SUGGESTIONS, SMALL)}
        choice = usual(choices(links.get(wanted.lower(), wanted)))
        print(f"{choice.name}, {choice.label}, {choice.size / 1e9:.1f} GB")
        downloads.start(choice)
        while (status := downloads.status())["state"] == "downloading":
            done = status["received"] / status["size"]
            print(f"\r{status['state']} {done:4.0%}", end="", flush=True)
            time.sleep(0.5)
        print()
        if status["state"] != "done":
            raise DownloadError(status["detail"])
        print(f"Saved in {config.MODELS / choice.repo}")
    except DownloadError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        downloads.pause()
        sys.exit("\nStopped. Run it again to continue.")


if __name__ == "__main__":
    main()
