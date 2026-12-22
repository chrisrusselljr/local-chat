"""Read, search and edit text files inside the chat's folder."""

from __future__ import annotations

import difflib
import os
import tempfile
import time
import uuid
from pathlib import Path

from .. import config
from . import Action, Context, Tool, ToolError, numbered_lines

MAX_FILE_BYTES = 2_000_000
MAX_ENTRIES = 300
MAX_MATCHES = 60
SEARCH_SECONDS = 10

SKIPPED_FOLDERS = {
    *(".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv"),
    *(".mypy_cache", ".pytest_cache", ".next", "DerivedData"),
}
SECRET_FOLDERS = {".ssh", ".aws", ".gnupg", ".kube"}
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".keychain-db")


# -- Paths and text ----------------------------------------------------------


def is_secret(path: Path) -> bool:
    parts = [part.lower() for part in path.parts]  # As the Mac's disk sees them.
    name = parts[-1] if parts else ""
    return (
        name.startswith((".env", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"))
        or name.endswith(SECRET_SUFFIXES)
        or name in (".npmrc", ".netrc", ".git-credentials")
        or any(part in SECRET_FOLDERS for part in parts)
    )


def resolve(folder: Path, name: str) -> Path:
    """An absolute path that is really inside `folder`, symlinks included."""
    root = folder.resolve()
    path = (root / Path(name).expanduser()).resolve()
    if not path.is_relative_to(root):
        raise ToolError(f"{name} is outside the chat's folder.")
    asked = Path(name)  # A link can have a harmless name on either end.
    asked = Path(asked.name) if asked.is_absolute() else asked
    if is_secret(asked) or is_secret(path.relative_to(root)):
        raise ToolError(f"{name} looks like it holds secrets, so it is off limits.")
    return path


def read_text(path: Path) -> str:
    if not path.is_file():
        raise ToolError(f"{path.name} is not a file.")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ToolError(f"{path.name} is over 2 MB. Search it instead.")
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise ToolError(f"{path.name} is not a text file.") from None
    if "\0" in text:
        raise ToolError(f"{path.name} is not a text file.")
    return text


def _relative(context: Context, path: Path) -> str:
    """How to show a path: relative, or the folder's own name for its top."""
    root = context.folder.resolve()
    return root.name if path == root else str(path.relative_to(root))


# -- Reading -----------------------------------------------------------------


def list_files(context: Context, path: str = ".") -> Action:
    folder = resolve(context.folder, path)

    def run() -> str:
        if not folder.is_dir():
            raise ToolError(f"{path} is not a folder.")
        entries = sorted(folder.iterdir(), key=lambda e: (e.is_file(), e.name.lower()))
        names = [
            f"{entry.name}/" if entry.is_dir() else entry.name
            for entry in entries
            if entry.name != ".DS_Store" and not is_secret(Path(entry.name))
        ]
        if len(names) > MAX_ENTRIES:
            extra = len(names) - MAX_ENTRIES
            names = names[:MAX_ENTRIES] + [f"[{extra} more not shown]"]
        return "\n".join(names) or "(empty folder)"

    return Action(f"Listed {_relative(context, folder)}", run)


def read_file(
    context: Context, path: str, start_line: int = 1, line_count: int = 600
) -> Action:
    file = resolve(context.folder, path)

    def run() -> str:
        return numbered_lines(read_text(file), start_line, line_count, name=path)

    return Action(f"Read {_relative(context, file)}", run)


def search_files(context: Context, query: str, path: str = ".") -> Action:
    top = resolve(context.folder, path)
    if not query.strip():
        raise ToolError("query must not be empty.")

    def run() -> str:
        needle, matches = query.lower(), []
        deadline = time.monotonic() + SEARCH_SECONDS
        for file in _walk(top):
            context.cancel.check()
            if time.monotonic() > deadline:
                matches.append(
                    "[Stopped early: this folder is large. Narrow the path.]"
                )
                break
            try:
                lines = read_text(file).splitlines()
            except (ToolError, OSError):
                continue
            name = _relative(context, file)
            matches += [
                f"{name}:{number}: {line.strip()[:240]}"
                for number, line in enumerate(lines, 1)
                if needle in line.lower()
            ]
            if len(matches) >= MAX_MATCHES:
                matches[MAX_MATCHES:] = ["[More matches not shown. Narrow the search.]"]
                break
        return "\n".join(matches) or "No matches."

    return Action(f"Searched for “{query[:60]}”", run)


def _walk(top: Path):
    if top.is_file():
        yield top
        return
    for folder, folders, names in os.walk(top):
        folders[:] = sorted(
            f for f in folders if f.lower() not in SKIPPED_FOLDERS | SECRET_FOLDERS
        )
        for name in sorted(names):
            file = Path(folder) / name
            if not file.is_symlink() and not is_secret(Path(name)):
                yield file


# -- Writing -----------------------------------------------------------------


def edit_file(context: Context, path: str, old_text: str, new_text: str) -> Action:
    file = resolve(context.folder, path)
    before = read_text(file)
    count = before.count(old_text) if old_text else 0
    if count == 0:
        raise ToolError(
            f"old_text was not found in {path}. Read the file and copy it exactly."
        )
    if count > 1:
        raise ToolError(
            f"old_text appears {count} times in {path}. Include more surrounding lines."
        )
    return _replace(context, file, before, before.replace(old_text, new_text))


def write_file(context: Context, path: str, content: str) -> Action:
    file = resolve(context.folder, path)
    before = read_text(file) if file.exists() else None
    return _replace(context, file, before, content)


def _replace(context: Context, file: Path, before: str | None, after: str) -> Action:
    name = _relative(context, file)
    if before == after:
        raise ToolError(f"{name} already has exactly this content.")

    def run() -> str:
        current = read_text(file) if file.exists() else None
        if current != before:
            raise ToolError(f"{name} changed in the meantime. Read it again first.")
        if before is not None:
            _back_up(file, before)
        _write_atomically(file, after)
        return f"Saved {name}."

    return Action(
        title=f"{'Create' if before is None else 'Edit'} {name}",
        detail=_diff(before or "", after),
        needs_approval=True,
        run=run,
    )


def _diff(before: str, after: str) -> str:
    lines = difflib.unified_diff(
        before.splitlines(), after.splitlines(), lineterm="", n=3
    )
    return "\n".join(
        list(lines)[2:]
    )  # Drop the ---/+++ header; the title has the name.


def _back_up(file: Path, text: str) -> None:
    config.BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H.%M.%S")
    backup = config.BACKUPS / f"{stamp} {uuid.uuid4().hex[:6]} {file.name}"
    backup.write_text(text, encoding="utf-8")
    backup.chmod(0o600)


def _write_atomically(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    mode = file.stat().st_mode & 0o777 if file.exists() else 0o644
    descriptor, temporary = tempfile.mkstemp(dir=file.parent, prefix=".local-chat-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, file)
    except BaseException:
        os.unlink(temporary)
        raise


PATH = {"type": "string", "description": "Path relative to the folder"}

TOOLS = [
    Tool(
        "list_files",
        "List the files and subfolders in a folder.",
        {"path": PATH},
        list_files,
    ),
    Tool(
        "read_file",
        "Read a text file with line numbers. Use start_line to continue a long file.",
        {
            "path": PATH,
            "start_line": {"type": "integer"},
            "line_count": {"type": "integer"},
        },
        read_file,
        required=("path",),
    ),
    Tool(
        "search_files",
        "Find literal text (case-insensitive) in files under a path.",
        {"query": {"type": "string"}, "path": PATH},
        search_files,
        required=("query",),
    ),
    Tool(
        "edit_file",
        "Replace one exact passage in a file. old_text must match the file exactly, "
        "without line numbers, and occur once.",
        {
            "path": PATH,
            "old_text": {"type": "string"},
            "new_text": {"type": "string"},
        },
        edit_file,
        required=("path", "old_text", "new_text"),
    ),
    Tool(
        "write_file",
        "Create a file, or replace a whole file. Prefer edit_file for small changes.",
        {"path": PATH, "content": {"type": "string"}},
        write_file,
        required=("path", "content"),
    ),
]
