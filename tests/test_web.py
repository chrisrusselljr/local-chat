import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler
from unittest.mock import Mock, patch

from localchat import config
from localchat.model import Cancel, Cancelled
from localchat.server import Server
from localchat.tools import Context, ToolError, github, web

from .support import TestCase

PAGE = """<html><title>Docs</title><nav>Menu</nav><script>bad()</script>
<svg><title>Logo</title></svg><form><h1>Install</h1><p>Run   it, see <a href="https://a.com/b">the guide</a>.</p>
<pre>line 1
  line 2</pre></html>"""


class Site(BaseHTTPRequestHandler):
    """A tiny website that is also a stand-in for Tavily."""

    def do_GET(self):
        if self.path == "/away":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/private")
            return self.end_headers()
        if self.path == "/ftp":
            self.send_response(302)
            self.send_header("Location", "ftp://127.0.0.1:1/private")
            return self.end_headers()
        self.answer(PAGE.encode(), "text/html")

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers["Authorization"] != "Bearer tvly-good-key":
            return self.send_error(401)
        result = {
            "title": "T",
            "url": "https://t.com",
            "content": "<b>Hi</b> &amp; bye",
        }
        self.answer(json.dumps({"results": [result]}).encode(), "application/json")

    def answer(self, body: bytes, kind: str):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class WebTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        server = Server(("127.0.0.1", 0), Site)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.site = f"http://127.0.0.1:{server.server_port}"
        self.context = Context(None, Cancel())

    def test_private_addresses_are_refused(self):
        for url in (
            self.site,
            "http://localhost/",
            "http://[::1]/",
            "http://10.0.0.1/",
        ):
            with self.subTest(url), self.assertRaisesRegex(ToolError, "Only public"):
                web.read_page(self.context, url).run()
        for url in ("file:///etc/passwd", "ftp://a.com"):
            with self.assertRaises(ToolError):
                web.read_page(self.context, url)

    def test_a_redirect_to_a_private_address_is_refused(self):
        with patch.object(web, "_public_address", return_value="127.0.0.1") as check:
            check.side_effect = ["127.0.0.1", ToolError("Only public websites")]
            with self.assertRaisesRegex(ToolError, "Only public"):
                web.read_page(self.context, self.site + "/away").run()
        with patch.object(web, "_public_address", return_value="127.0.0.1"):
            with self.assertRaisesRegex(ToolError, "only web pages"):
                web.read_page(self.context, self.site + "/ftp").run()

    def test_a_page_becomes_readable_text(self):
        with patch.object(web, "_public_address", return_value="127.0.0.1"):
            text = web.read_page(self.context, self.site).run()
        self.assertIn("# Install", text)
        self.assertIn("Run it, see the guide (https://a.com/b).", text)
        self.assertIn("```\nline 1\n  line 2\n```", text)
        self.assertTrue(text.startswith("Docs\n"))
        self.assertNotIn("Menu", text)
        self.assertNotIn("bad()", text)

    def test_odd_addresses_are_explained(self):
        for url in ("http://.example.com/", "https://a b.invalid/x y"):
            with self.subTest(url), self.assertRaises(ToolError):
                web.read_page(self.context, url).run()

    def test_with_a_folder_open_unseen_links_need_a_yes(self):
        """A made-up link could smuggle file contents out."""
        seen = "https://a.com/known"
        context = Context(self.folder, Cancel(), seen=f"See {seen}")
        self.assertFalse(web.read_page(context, seen).needs_approval)
        self.assertTrue(web.read_page(context, "https://a.com/?x=1").needs_approval)

    def test_a_search_key_is_checked_then_kept_private(self):
        with patch.object(web, "TAVILY", self.site):
            with self.assertRaisesRegex(ToolError, "did not accept"):
                web.save_search_key("tvly-wrong-key")
            self.assertFalse(config.SEARCH_KEY.exists())
            web.save_search_key("tvly-good-key")
            self.assertEqual(config.SEARCH_KEY.stat().st_mode & 0o777, 0o600)
            result = web.web_search(self.context, "x").run()
        self.assertEqual(result, "T\nhttps://t.com\nHi & bye")


class GitHubTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        path = patch.object(github, "login_path", lambda: "")  # It is remembered.
        path.start()
        self.addCleanup(path.stop)
        self.context = Context(None, Cancel())

    def read(self, answers: dict, *args) -> str:
        with patch.object(github, "_get", lambda _, path, *__, **___: answers[path]):
            return github.read_repository(self.context, *args).run()

    def test_a_file_is_read_with_line_numbers(self):
        content = base64.b64encode(b"a\nb").decode()
        answers = {"repos/o/r/contents/x%20y.py": {"type": "file", "content": content}}
        address = "https://github.com/o/r.git"
        self.assertEqual(self.read(answers, address, "x y.py"), "1\ta\n2\tb")

    def test_addresses_that_are_not_repositories_are_refused(self):
        for name, path in (("just-a-name", ""), ("o/r", "../../user"), ("o/r?x=1", "")):
            with self.assertRaises(ToolError):
                github.read_repository(self.context, name, path)

    def test_a_short_break_is_taken_and_a_long_one_is_explained(self):
        said = []
        self.context.on_status = said.append

        def ask(*messages):
            """GitHub refuses with each of these, and then finds nothing."""
            answers = [Mock(returncode=1, stderr=message) for message in messages]
            answers.append(Mock(returncode=0, stdout='{"items": []}'))
            with patch.object(github.subprocess, "run", side_effect=answers):
                return github.search_code(self.context, "x").run()

        def too_soon(seconds):
            return f"gh: try again in {seconds}s (HTTP 429)"

        self.assertIn("No code matched", ask(too_soon(0.1)))
        self.assertEqual(said, ["GitHub asks to wait 1 seconds"])
        with self.assertRaisesRegex(ToolError, "about 10 min. Do not ask"):
            ask(too_soon(600))
        with self.assertRaises(github.TooOften):  # It still refuses: do not insist.
            ask(too_soon(0.1), too_soon(0.1))
        self.context.cancel.set()
        with self.assertRaises(Cancelled):
            ask(too_soon(30))

    def test_the_break_lasts_until_the_count_restarts(self):
        counts = {
            "code_search": {"remaining": 0, "reset": time.time() + 20},
            "core": {"remaining": 0, "reset": time.time() + 1200},
            "search": {"remaining": 9, "reset": time.time() + 5},
        }
        refused = "gh: API rate limit exceeded for user (HTTP 403)"
        with patch.object(github, "_ask", lambda path: {"resources": counts}):
            for path, seconds in (
                ("search/code", 21),
                ("repos/o/r", 1201),
                ("search/repositories", github.MAX_WAIT),  # Another kind of limit.
            ):
                self.assertAlmostEqual(github._break(path, refused), seconds, delta=1)

    def test_only_get_requests_are_made(self):
        with patch.object(github.subprocess, "run") as run:
            run.return_value.returncode, run.return_value.stdout = 0, "{}"
            github._ask("search/code", q="x")
        command = run.call_args[0][0]
        self.assertEqual(command[:4], ["gh", "api", "--method", "GET"])
