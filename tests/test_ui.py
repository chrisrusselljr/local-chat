"""The interface, driven in the same web engine the Mac app uses."""

import platform
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from .support import call, say, think
from .test_server import ServerTestCase

ROOT = Path(__file__).parent.parent
RUNNER = ROOT / "build/webview"
HELPERS = """
const $ = (selector) => document.querySelector(selector);
const all = (selector) => [...document.querySelectorAll(selector)];
const until = async (check, what = check) => {
  for (const end = Date.now() + 5000; Date.now() < end; ) {
    const value = check();
    if (value) return value;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error("Never happened: " + what);
};
const button = (label) => all("button").findLast((b) => b.textContent.trim() === label);
const press = async (label) => (await until(() => button(label), label)).click();
const type = (text) => {
  $("#prompt").value = text;
  $("#prompt").dispatchEvent(new Event("input"));
};
const send = (text) => (type(text), $("#composer").requestSubmit());
const settled = () => until(() => $(".assistant:last-child .retry"), "a finished reply");
const equal = (got, expected) => {
  if (JSON.stringify(got) !== JSON.stringify(expected))
    throw new Error(`Got ${JSON.stringify(got)}, expected ${JSON.stringify(expected)}`);
};
await until(() => $("#model").textContent);
"""


@unittest.skipUnless(
    platform.system() == "Darwin" and shutil.which("swiftc"), "needs a Mac with Swift"
)
class InterfaceTest(ServerTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        source = ROOT / "tests/ui/webview.swift"
        if not RUNNER.exists() or RUNNER.stat().st_mtime < source.stat().st_mtime:
            RUNNER.parent.mkdir(exist_ok=True)
            subprocess.run(["swiftc", str(source), "-o", str(RUNNER)], check=True)

    def check(self, script: str) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".js") as file:
            file.write(HELPERS + script)
            file.flush()
            result = subprocess.run(
                [RUNNER, f"http://{self.host}/", file.name],
                capture_output=True,
                text=True,
                timeout=15,
            )
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_a_reply_appears_with_its_thinking_and_the_chat_is_listed(self):
        self.model.steps = [think("Let me see.") + say("Hello **you**")]
        self.check(
            """
            send("Hi");
            await settled();
            equal($(".prose strong").textContent, "you");
            equal($(".thinking .body").textContent, "Let me see.");
            await until(() => $("#title").textContent === "A short title");
            await until(() => $(".chat-row.selected a").title === "A short title");
            equal($("#prompt").value, "");
        """
        )

    def test_copy_takes_only_the_answer_formatted_and_as_clean_text(self):
        answer = (
            "Dear **Sam**,\n\n1. One\n   - deeper\n2. Two\n\n| A | B |\n|---|---|\n"
            "| 1 | [z](https://z.com) |\n\n```py\na = 1\n\n\nb = 2\n```\n\nBest,\nChris"
        )
        self.model.steps = [
            call(("make_plan", {"steps": ["a", "b"]}), text="I will look."),
            say(answer),
        ]
        self.check(
            """
            let copied;
            Object.defineProperty(navigator, "clipboard", { value: {
              write: async ([item]) => (copied = item),
              writeText: async (text) => (copied = text),
            }});
            const read = async (kind) => (await copied.getType(kind)).text();
            send("Write it");
            await settled();
            await press("Copy Markdown");
            equal(copied.startsWith("Dear **Sam**"), true);
            all(".assistant .actions button")[0].click();
            await until(() => typeof copied === "object");
            equal(await read("text/plain"), "Dear Sam,\\n\\n1. One\\n    • deeper\\n2. Two\\n\\n"
              + "A\\tB\\n1\\tz (https://z.com)\\n\\na = 1\\n\\n\\nb = 2\\n\\nBest,\\nChris");
            const html = await read("text/html");
            equal(/class=|style=|<button|I will look/.test(html), false);
            equal(html.includes("<strong>Sam</strong>"), true);
        """
        )

    def test_selecting_and_copying_leaves_the_apps_colours_behind(self):
        self.model.steps = [say("Some **bold** words")]
        self.check(
            """
            send("Hi");
            await settled();
            getSelection().selectAllChildren($(".assistant"));
            const clipboardData = new DataTransfer();
            $(".prose").dispatchEvent(new ClipboardEvent("copy", { clipboardData, bubbles: true }));
            equal(clipboardData.getData("text/plain"), "Some bold words");
            equal(/class=|style=/.test(clipboardData.getData("text/html")), false);
        """
        )

    def test_part_of_a_list_or_table_keeps_its_shape(self):
        self.model.steps = [
            say("3. a\n4. b\n5. c\n\n| A | B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |")
        ]
        self.check(
            """
            send("Hi");
            await settled();
            const copy = (parent, from, to) => {
              const range = document.createRange();
              range.setStart(parent, from);
              range.setEnd(parent, to);
              getSelection().removeAllRanges();
              getSelection().addRange(range);
              const clipboardData = new DataTransfer();
              parent.dispatchEvent(new ClipboardEvent("copy", { clipboardData, bubbles: true }));
              return clipboardData.getData("text/plain");
            };
            const [list, rows] = [$(".prose ol"), $(".prose tbody")];
            equal(copy(list, 0, list.childNodes.length), "3. a\\n4. b\\n5. c");
            equal(copy(rows, 0, rows.childNodes.length), "1\\t2\\n3\\t4");
            const second = [...list.childNodes].indexOf(list.children[1]);
            equal(copy(list, second, list.childNodes.length), "4. b\\n5. c");
            equal(copy(list.children[1].firstChild, 0, 1), "b");
        """
        )

    def test_a_message_is_not_lost_when_its_folder_is_gone(self):
        self.check(
            f"""
            localStorage.setItem("options", JSON.stringify({{ folder: "{self.home}/gone" }}));
            all("#new-chat")[0].click();
            await until(() => $("#folder").textContent === "gone");
            send("A long thought");
            await until(() => $("#notice").textContent.includes("no folder"));
            equal($("#prompt").value, "A long thought");
        """
        )

    def test_a_queued_message_is_sent_even_if_you_looked_away(self):
        self.model.hold = threading.Event()
        other = self.store.create_chat()["id"]
        self.store.update_chat(other, title="Other")
        threading.Timer(1.5, self.model.hold.set).start()
        self.check(
            """
            const open = (title) => $(`.chat-row a[title="${title}"]`).click();
            send("First");
            await until(() => $("#send[data-stops]"));
            send("Second");
            open("Other");
            await until(() => $("#title").textContent === "Other");
            await until(() => $('.chat-row a[title="A short title"]'));
            await new Promise((resolve) => setTimeout(resolve, 300));
            open("A short title");
            await until(() => all(".user").length === 2);
        """
        )

    def test_permission_is_asked_in_the_chat(self):
        run = call(("run_command", {"command": "echo ran"}))
        self.model.steps = [run, say("All done")]
        chat = self.store.create_chat({"folder": str(self.folder)})
        self.store.add_message(
            chat["id"], "user", [{"type": "text", "text": "Earlier"}]
        )
        self.check(
            """
            await until(() => $(".chat-row a")).then((row) => row.click());
            await until(() => $(".user"));
            send("Go");
            await until(() => $(".approval"));
            equal($(".approval pre").textContent, "echo ran");
            await press("Run");
            await settled();
            equal(all(".step .output").at(-1).textContent, "ran");
        """
        )

    def test_messages_sent_early_wait_their_turn_and_stop_hands_them_back(self):
        self.model.hold = threading.Event()
        self.check(
            """
            send("First");
            await until(() => $("#send[data-stops]"));
            send("Second");
            equal($(".queued span").textContent, "Next: Second");
            $("#send").click();
            await settled();
            equal($("#prompt").value, "Second");
            equal($(".outcome").textContent, "Stopped");
        """
        )

    def test_editing_a_message_replaces_what_followed(self):
        self.model.steps = [say("One"), say("Two")]
        self.check(
            """
            send("First");
            await settled();
            await press("Edit");
            equal($("#prompt").value, "First");
            send("Better");
            await until(() => $(".user .bubble").textContent === "Better");
            await settled();
            equal(all(".message").length, 2);
        """
        )

    def test_a_deleted_chat_can_be_brought_back(self):
        self.model.steps = [say("Keep me")]
        self.check(
            """
            send("Hi");
            await settled();
            $(".chat-row .icon-button").click();
            await until(() => !$(".chat-row"));
            await press("Undo");
            await until(() => $(".prose")?.textContent.trim() === "Keep me");
        """
        )

    def test_search_shows_matching_chats(self):
        for text in ("About whales", "About trains"):
            chat = self.store.create_chat()["id"]
            self.store.add_message(chat, "user", [{"type": "text", "text": text}])
        self.check(
            """
            $("#search").value = "whale";
            $("#search").dispatchEvent(new Event("input"));
            await until(() => all(".chat-row").length === 1);
            equal($(".chat-row small").textContent, "About whales");
        """
        )

    def test_pages_and_replies_cannot_run_scripts(self):
        self.model.steps = [
            say("<img src=x onerror=boom()> <script>boom()</script> [a](javascript:b)")
        ]
        self.check(
            """
            send("Hi");
            await settled();
            equal(all(".prose img, .prose script, .prose a").length, 0);
        """
        )
