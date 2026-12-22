"""Look at code on GitHub through the `gh` command, signed in as you.

Every request is a GET. Nothing here can change anything on GitHub.
"""

from __future__ import annotations

import base64
import contextlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

from . import (
    Action,
    Context,
    Tool,
    ToolError,
    TryLater,
    numbered_lines,
    unless_stopped,
)
from .commands import login_path

MAX_TREE = 400
MAX_WAIT = 60  # Seconds to wait when GitHub has been asked too often.
LIMITS = {"search/code": "code_search", "search/repositories": "search"}


class TooOften(TryLater):
    """GitHub allows 10 code searches and 30 other searches a minute."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        super().__init__(
            "GitHub has been asked too often. It answers again in about "
            f"{max(1, round(seconds / 60))} min. Do not ask it again before then: "
            "answer with what you have, and say what you could not check."
        )


class NotThere(ToolError):
    pass


def installed() -> bool:
    return shutil.which("gh", path=login_path()) is not None


def _get(context: Context, path: str, *headers: str, **params) -> dict | list:
    """Ask GitHub. If it wants a short break, take it and ask once more."""

    def ask() -> dict | list:
        return unless_stopped(context.cancel, lambda: _ask(path, *headers, **params))

    try:
        return ask()
    except TooOften as limit:
        if limit.seconds > MAX_WAIT:
            raise
        context.on_status(f"GitHub asks to wait {limit.seconds:.0f} seconds")
        context.cancel.wait(limit.seconds)
        return ask()


def _ask(path: str, *headers: str, **params) -> dict | list:
    command = ["gh", "api", "--method", "GET", path]
    for header in headers:
        command += ["-H", header]
    for name, value in params.items():
        command += ["-f", f"{name}={value}"]
    environment = {
        "PATH": login_path(),
        "HOME": str(Path.home()),
        "GH_PROMPT_DISABLED": "1",
    }
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=30, env=environment
        )
    except subprocess.TimeoutExpired:
        raise TryLater("GitHub took too long to answer.") from None
    if result.returncode:
        raise _error(path, result.stderr)
    return json.loads(result.stdout)


def _error(path: str, message: str) -> ToolError:
    if "auth login" in message or "HTTP 401" in message:
        return ToolError(
            "GitHub is not signed in. The user can run “gh auth login” in Terminal."
        )
    if "HTTP 429" in message or "rate limit" in message.lower():
        return TooOften(_break(path, message))
    if "HTTP 404" in message:
        return NotThere("Not found on GitHub. Check the repository name and path.")
    if "error connecting" in message:
        return TryLater("GitHub cannot be reached. Is this Mac online?")
    return ToolError(f"GitHub: {message.strip()[:300]}")


def _break(path: str, message: str) -> float:
    """Seconds until it answers again: as it says, or else when the count restarts."""
    if stated := re.search(r"try again in ([\d.]+)s", message):
        return float(stated[1]) + 1
    if path != "rate_limit":  # Asking for that is always free.
        with contextlib.suppress(ToolError):
            limit = _ask("rate_limit")["resources"][LIMITS.get(path, "core")]
            if not limit["remaining"]:
                return max(1, limit["reset"] - time.time() + 1)
    return MAX_WAIT


# -- Tools -------------------------------------------------------------------


def search_repositories(context: Context, query: str, sort: str = "") -> Action:
    if sort not in ("", "stars", "updated"):
        raise ToolError("sort must be stars or updated.")

    def run() -> str:
        params = {"q": query, "per_page": 10} | ({"sort": sort} if sort else {})
        found = _get(context, "search/repositories", **params)["items"]
        return "\n\n".join(map(_describe, found)) or (
            "No repositories matched. Use fewer, more general words."
        )

    return Action(f"Searched GitHub for “{query[:60]}”", run)


def _describe(repo: dict) -> str:
    facts = [
        f"★ {repo['stargazers_count']:,}",
        repo["language"],
        (repo["license"] or {}).get("spdx_id"),
        f"updated {repo['pushed_at'][:10]}",
        "archived" if repo["archived"] else None,
    ]
    return (
        f"{repo['full_name']} ({', '.join(filter(None, facts))})\n"
        f"{repo['html_url']}\n{(repo['description'] or 'No description')[:300]}"
    )


def search_code(context: Context, query: str) -> Action:
    def run() -> str:
        found = _get(
            context,
            "search/code",
            "Accept: application/vnd.github.text-match+json",
            q=query,
            per_page=12,
        )["items"]
        return "\n\n".join(map(_excerpt, found)) or (
            "No code matched. GitHub matches exact words; try one distinctive name."
        )

    return Action(f"Searched code on GitHub for “{query[:60]}”", run)


def _excerpt(item: dict) -> str:
    matches = [m["fragment"].strip()[:300] for m in item.get("text_matches", [])[:2]]
    return "\n".join([f"{item['repository']['full_name']}: {item['path']}", *matches])


def read_repository(
    context: Context, repository: str, path: str = "", start_line: int = 1
) -> Action:
    repository = re.sub(r"^(https?://)?github\.com/|\.git$|/$", "", repository.strip())
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
        raise ToolError("repository must look like owner/name.")
    path = path.strip("/ ")
    if ".." in path.split("/"):
        raise ToolError("path must be inside the repository.")

    def run() -> str:
        if not path:
            return _overview(context, repository)
        entry = _get(context, f"repos/{repository}/contents/{quote(path)}")
        if isinstance(entry, list):
            return "\n".join(
                f"{item['name']}/" if item["type"] == "dir" else item["name"]
                for item in entry
            )
        return numbered_lines(_decode(entry), start_line, name=path)

    return Action(f"Read {repository}{f': {path}' if path else ''}", run)


def _overview(context: Context, repository: str) -> str:
    """What the project is, every file it has, and its README."""
    about = _describe(repo := _get(context, f"repos/{repository}"))
    tree = _get(
        context, f"repos/{repository}/git/trees/{repo['default_branch']}", recursive=1
    )
    files = [item["path"] for item in tree["tree"] if item["type"] == "blob"]
    if len(files) > MAX_TREE:  # Too many to list: show the top two levels instead.
        files = sorted({"/".join(f.split("/")[:2]) for f in files})[:MAX_TREE]
        files.append("[Large repository: only the top two levels are listed]")
    try:
        readme = _decode(_get(context, f"repos/{repository}/readme"))[:7000]
    except NotThere:
        readme = "(none)"
    return f"{about}\n\nFiles:\n" + "\n".join(files) + f"\n\nREADME:\n{readme}"


def _decode(entry: dict) -> str:
    if entry.get("type") != "file" or not entry.get("content"):
        raise ToolError("That is not a text file GitHub can show (or it is over 1 MB).")
    try:
        return base64.b64decode(entry["content"]).decode("utf-8")
    except UnicodeDecodeError:
        raise ToolError("That is not a text file.") from None


TOOLS = [
    Tool(
        "search_github",
        "Find GitHub repositories. Use 2 to 4 key words. Qualifiers such as "
        "language:python or stars:>500 work.",
        {
            "query": {"type": "string"},
            "sort": {"type": "string", "description": "stars, updated, or omit"},
        },
        search_repositories,
        required=("query",),
    ),
    Tool(
        "search_github_code",
        "Find exact words in public code. Add repo:owner/name to look in one "
        "repository.",
        {"query": {"type": "string"}},
        search_code,
        required=("query",),
    ),
    Tool(
        "read_github",
        "Read a GitHub repository. Without a path: its description, file list and "
        "README. With a path: that file or folder.",
        {
            "repository": {"type": "string", "description": "owner/name"},
            "path": {"type": "string"},
            "start_line": {"type": "integer"},
        },
        read_repository,
        required=("repository",),
    ),
]
