"""Search the web and read pages.

Search uses Tavily when the user has added a (free) key, and Bing's public feed
otherwise. The feed is free of set-up but weak, and the model is told so.
"""

from __future__ import annotations

import html
import http.client
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from html.parser import HTMLParser

from .. import config
from . import Action, Context, Tool, ToolError, TryLater, unless_stopped

USER_AGENT = "LocalChat/1.0 (personal desktop app)"
MAX_BYTES = 3_000_000
PAGE_CHARS = 16_000
TAVILY = "https://api.tavily.com/search"


# -- Searching ---------------------------------------------------------------


def web_search(context: Context, query: str) -> Action:
    query = query.strip()
    if not 1 <= len(query) <= 400:
        raise ToolError("query must be 1–400 characters.")

    def run() -> str:
        return unless_stopped(context.cancel, lambda: _search(query))

    return Action(f"Searched the web for “{query}”", run)


def _search(query: str) -> str:
    try:
        key = config.SEARCH_KEY.read_text().strip()
    except FileNotFoundError:
        return (
            "[Basic search: results can miss the point. If they do, do not repeat the "
            "search; open a likely official page with read_page, or use GitHub.]\n\n"
            + bing(query)
        )
    return tavily(query, key)


def tavily(query: str, key: str) -> str:
    request = urllib.request.Request(
        TAVILY,
        json.dumps({"query": query, "max_results": 8}).encode(),
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            results = json.load(response)["results"]
    except urllib.error.HTTPError as error:
        reasons = {
            401: "Tavily did not accept the search key.",
            432: "This month's Tavily searches are used up.",
            433: "This month's Tavily searches are used up.",
        }
        raise ToolError(reasons.get(error.code, "Web search failed.")) from error
    except (OSError, ValueError, KeyError) as error:
        raise TryLater("Web search is unavailable. Is the Mac online?") from error
    return _format((r["title"], r["url"], r["content"]) for r in results)


def bing(query: str) -> str:
    address = "https://www.bing.com/search?" + urllib.parse.urlencode(
        {"format": "rss", "q": query}
    )
    request = urllib.request.Request(address, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            body = response.read(MAX_BYTES)
        if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
            raise ToolError("Web search returned something unexpected.")
        items = ElementTree.fromstring(body).findall("./channel/item")
    except (OSError, ElementTree.ParseError) as error:
        raise TryLater("Web search is unavailable. Is the Mac online?") from error
    fields = ("title", "link", "description")
    return _format([item.findtext(field, "") for field in fields] for item in items[:8])


def _format(results) -> str:
    blocks = [
        f"{title}\n{url}\n{re.sub(r'<[^>]*>', '', html.unescape(text))[:500]}"
        for title, url, text in results
        if url.startswith(("https://", "http://"))
    ]
    return "\n\n".join(blocks) or "No results."


# -- Reading pages -----------------------------------------------------------


def read_page(context: Context, url: str, part: int = 1) -> Action:
    address = urllib.parse.urlsplit(url)
    if address.scheme not in ("http", "https") or not address.hostname:
        raise ToolError("url must start with https://.")

    def run() -> str:
        title, text = unless_stopped(context.cancel, lambda: _fetch(url))
        parts = max(1, -(-len(text) // PAGE_CHARS))
        if not 1 <= part <= parts:
            raise ToolError(f"This page has {parts} parts.")
        shown = text[(part - 1) * PAGE_CHARS : part * PAGE_CHARS]
        more = f"\n\n[Part {part} of {parts}]" if parts > 1 else ""
        return f"{title}\n{url}\n\n{shown}{more}"

    # A made-up address could carry private file contents out inside the link, so
    # with a folder open, only links that already appeared in the chat open freely.
    return Action(
        title=f"Read {address.hostname}{address.path.rstrip('/')}"[:90],
        detail=url,
        needs_approval=context.folder is not None and url not in context.seen,
        run=run,
    )


def _fetch(url: str) -> tuple[str, str]:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/*;q=0.9"}
    )
    try:
        with _opener.open(request, timeout=20) as response:
            kind = response.headers.get_content_type()
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read(MAX_BYTES).decode(charset, "replace")
    except urllib.error.HTTPError as error:
        raise ToolError(f"The page answered with an error ({error.code}).") from error
    except (OSError, http.client.HTTPException, LookupError, ValueError) as error:
        raise TryLater(f"Could not open the page: {error}.") from error
    if kind in ("text/html", "application/xhtml+xml"):
        page = _PageText()
        page.feed(body)
        text = page.text()
        if len(text) < 200:
            text += "\n[Little readable text: this page may need a browser.]"
        return page.title.strip(), text
    if kind.startswith("text/") or kind in ("application/json", "application/xml"):
        return "", body
    raise ToolError(f"This is not a readable page ({kind}).")


def _public_address(host: str) -> str:
    """Keep the model away from this Mac and the home network."""
    try:
        found = [entry[4][0] for entry in socket.getaddrinfo(host, None)]
    except (OSError, UnicodeError):
        raise ToolError(f"There is no website at {host}.") from None
    if not all(ipaddress.ip_address(address).is_global for address in found):
        raise ToolError("Only public websites can be opened.")
    return found[0]


def _connect_publicly(address, *args, **kwargs) -> socket.socket:
    """Connect to the very address that was checked: a name can change its answer."""
    host, port = address
    return socket.create_connection((_public_address(host), port), *args, **kwargs)


class _PublicHTTP(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_publicly


class _PublicHTTPS(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _connect_publicly


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, request):
        return self.do_open(_PublicHTTP, request)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_PublicHTTPS, request)


class _NoFTP(urllib.request.FTPHandler):
    def ftp_open(self, request):
        raise urllib.error.URLError("only web pages can be opened")


# Redirects go through the same connections, so they are checked too.
_opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), _HTTPHandler, _HTTPSHandler, _NoFTP
)


class _PageText(HTMLParser):
    """Keeps the words, headings, links and code of a page; drops the furniture."""

    HIDDEN = {"script", "style", "noscript", "svg", "nav", "footer", "aside"}
    BLOCKS = {"p", "div", "section", "article", "li", "tr", "table", "ul", "ol", "br"}
    HEADINGS = {"h1": "# ", "h2": "## ", "h3": "### ", "h4": "#### "}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._pieces: list[str] = []
        self._hidden = 0
        self._in_title = self._in_code = False
        self._link = ""

    def handle_starttag(self, tag, attrs) -> None:
        if tag in self.HIDDEN:
            self._hidden += 1
        elif tag == "title":
            self._in_title = not self._hidden  # An icon can have one too.
        elif tag in self.HEADINGS:
            self._pieces.append(f"\n\n{self.HEADINGS[tag]}")
        elif tag == "pre":
            self._in_code = True
            self._pieces.append("\n```\n")
        elif tag == "li":
            self._pieces.append("\n- ")
        elif tag in self.BLOCKS:
            self._pieces.append("\n")
        elif tag in ("td", "th"):
            self._pieces.append(" | ")
        elif tag == "a":
            link = dict(attrs).get("href") or ""
            self._link = link if link.startswith("http") else ""

    def handle_endtag(self, tag) -> None:
        if tag in self.HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag == "title":
            self._in_title = False
        elif tag == "pre":
            self._in_code = False
            self._pieces.append("\n```\n")
        elif tag == "a" and self._link and not self._hidden:
            self._pieces.append(f" ({self._link})")
            self._link = ""
        elif tag in self.HEADINGS or tag in self.BLOCKS:
            self._pieces.append("\n")

    def handle_data(self, data) -> None:
        if self._in_title:
            self.title += data
        elif not self._hidden:
            self._pieces.append(data if self._in_code else re.sub(r"\s+", " ", data))

    def text(self) -> str:
        text = re.sub(r"[ \t]+\n", "\n", "".join(self._pieces))
        return re.sub(r"\n{3,}", "\n\n", text).strip()


def save_search_key(key: str) -> None:
    """Check a Tavily key with one real search, then keep it."""
    if not re.fullmatch(r"[\w-]{10,200}", key):
        raise ToolError("That does not look like a Tavily key.")
    tavily("test", key)
    descriptor = os.open(
        config.SEARCH_KEY, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
    )
    with os.fdopen(descriptor, "w") as file:
        file.write(key + "\n")


TOOLS = [
    Tool(
        "web_search",
        "Search the web. Returns links and short excerpts. Never put private text "
        "in the query.",
        {"query": {"type": "string"}},
        web_search,
        required=("query",),
    ),
    Tool(
        "read_page",
        "Read a public web page as text. Excerpts are not enough to rely on; open "
        "the page.",
        {
            "url": {"type": "string"},
            "part": {"type": "integer", "description": "For long pages; starts at 1"},
        },
        read_page,
        required=("url",),
    ),
]
