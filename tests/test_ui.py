"""The interface, driven in the same web engine the Mac app uses."""

import json
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from .support import call, say, slowly, think, unfinished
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
        """Run `script` in the page. A “// reload” line reloads before the rest."""
        visits = re.split(r"\n *// reload\n", script)
        with tempfile.NamedTemporaryFile("w", suffix=".js") as file:
            file.write("\n// reload\n".join(HELPERS + visit for visit in visits))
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
            call(("list_files", {}), text="I will look."),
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

    def test_a_prompt_with_code_inside_is_one_block_to_copy(self):
        prompts = [
            "# Task\n\n```python\na = 1\n```\n\n1. Run\n   ```sh\n   ls\n   ```\n\nDone.",
            "# Task\n\nAnswer like this:\n```\nok\n```\n\nDone.",
        ]
        self.model.steps = [
            say(f"Here:\n\n```markdown\n{prompts[0]}\n```\nPaste it."),
            say(f"```\n{prompts[1]}\n```\n\nOr:\n\n```sh\nls\n```\n\nBye."),
        ]
        self.check(
            """
            let copied;
            Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => (copied = text) } });
            const copies = () => all(".assistant:last-child .code button").map((button) => (button.click(), copied));
            send("One");
            await settled();
            equal(copies(), [PROMPTS[0]]);
            equal($(".assistant:last-child .prose").lastElementChild.textContent.trim(), "Paste it.");
            send("Two");
            await until(() => all(".assistant").length === 2);
            await settled();
            equal(copies(), [PROMPTS[1], "ls"]);
        """.replace(
                "PROMPTS", json.dumps(prompts)
            )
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
            await until(() => $(".queued span")?.textContent === "Next: Second");
            $("#send").click();
            await settled();
            equal($("#prompt").value, "Second");
            equal($(".outcome").textContent, "Stopped");
        """
        )

    def test_a_message_can_jump_the_queue(self):
        self.model.steps = [
            unfinished("Half an answer"),
            unfinished("Urgent answer"),
            unfinished("Third answer"),
            say("Second answer"),
        ]
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            const queue = () => all(".queued span").map((span) => span.textContent);
            const answer = (text) => until(() => $(".assistant:last-child .prose")?.textContent.trim() === text, text);
            send("First");
            await answer("Half an answer");
            type("Second"); key();
            await until(() => queue().length === 1);
            type("Third"); key();
            await until(() => queue().length === 2);
            type("Urgent"); key({ metaKey: true });
            await answer("Urgent answer");
            equal(queue(), ["Next: Second", "Then: Third"]);
            equal($(".prose").textContent.trim(), "Half an answer");
            all(".queued [title^='Send now']")[1].click();
            await answer("Third answer");
            key({ metaKey: true });
            await answer("Second answer");
            await settled();
            equal(all(".user .bubble").map((b) => b.textContent), ["First", "Urgent", "Third", "Second"]);
            equal(queue(), []);
        """
        )

    def test_the_queue_survives_a_refresh(self):
        self.model.steps = [unfinished("Half")]
        self.check(
            """
            send("First");
            await until(() => $(".prose"));
            send("Second");
            await until(() => $(".queued"));
            // reload
            await until(() => $(".queued span")?.textContent === "Next: Second");
            $(".queued [title^=Don]").click();
            await until(() => !$(".queued"));
            // reload
            await until(() => $(".prose"));
            equal($(".queued"), null);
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
            $(".chat-row [title^=Delete]").click();
            await until(() => !$(".chat-row"));
            const above = $("#toast").getBoundingClientRect().bottom <= $("#composer").getBoundingClientRect().top;
            equal(above, true); // Or it hides the buttons.
            await press("Undo");
            await until(() => $(".prose")?.textContent.trim() === "Keep me");
            $(".chat-row [title^=Delete]").click();
            await until(() => !$(".chat-row"));
            $("#shelf").click();
            await until(() => $("#chats h2")?.textContent.startsWith("Deleted"));
            $(".chat-row [title^=Delete]").click();
            await press("Close");
            equal(all(".chat-row").length, 1);
            $(".chat-row [title^=Delete]").click();
            await press("Delete now");
            await until(() => !$(".chat-row"));
        """
        )
        self.assertEqual(self.store.shelf(), [])

    def test_several_chats_are_archived_together_and_found_again(self):
        for name in "ABCDE":
            chat = self.store.create_chat()["id"]
            self.store.update_chat(chat, title=name)
        self.check(
            """
            const row = (name) => $(`.chat-row a[title="${name}"]`);
            const names = () => all(".chat-row a").map((a) => a.title).join("");
            const click = (name, keys) => row(name).dispatchEvent(new MouseEvent("click", { ...keys, bubbles: true, cancelable: true }));
            await until(() => names() === "EDCBA");
            click("D", { metaKey: true });
            click("B", { shiftKey: true });
            equal($("#picked span").textContent, "3 chats");
            click("C", { metaKey: true });
            await press("Archive");
            await until(() => names() === "ECA");
            equal($("#picked").hidden, true);
            await press("Undo");
            await until(() => names() === "EDCBA");
            row("C").parentElement.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
            $("#menu button").click();
            await until(() => names() === "EDBA");
            $("#search").value = "c";
            $("#search").dispatchEvent(new Event("input"));
            await until(() => names() === "C");
            equal($(".chat-row small").textContent, "Archived");
            $("#shelf").click();
            await until(() => $("#chats h2")?.textContent === "Archived");
            row("C").click();
            await until(() => $("#title").textContent === "C");
            $(".chat-row [title^=Move]").click();
            await until(() => !$(".chat-row"));
            $("#shelf").click();
            await until(() => names() === "EDCBA");
        """
        )

    def long_chat(self, title: str, messages: int = 60) -> str:
        chat = self.store.create_chat()["id"]
        self.store.update_chat(chat, title=title)
        for n in range(messages):
            role = "assistant" if n % 2 else "user"
            text = f"{title} message {n}. " + "It goes on for a while. " * 30
            parts = [{"type": "text", "text": text}]
            self.store.add_message(chat, role, parts, {"status": "done"})
        return chat

    PLACE = """
        const scroller = $("#scroller"), pause = (ms) => new Promise((done) => setTimeout(done, ms));
        const show = async (title) => {
          (await until(() => $(`.chat-row a[title="${title}"]`))).click();
          await until(() => $("#title").textContent === title);
        };
        const top = (n) => Math.round(all(".message").find((m) => m.textContent.includes(` message ${n}.`))
          ?.getBoundingClientRect().top);
        const atEnd = () => scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 2;
    """

    def test_your_place_is_kept_through_other_chats_and_a_restart(self):
        self.long_chat("Short", 6)
        self.long_chat("Long")
        self.check(
            self.PLACE
            + """
            await show("Long");
            equal(atEnd(), true);
            while (!top(12)) { scroller.scrollTop -= 200; await pause(5); }
            scroller.scrollTop += top(12) - 150;
            await pause(200);
            const before = top(12);
            sessionStorage.setItem("before", before);
            await show("Short");
            equal(atEnd(), true);
            await show("Long");
            equal(top(12), before);
            equal($("#to-bottom").hidden, false);
            // reload
"""
            + self.PLACE
            + """
            await until(() => top(12));
            equal(top(12), Number(sessionStorage.getItem("before")));
            $("#to-bottom").click();
            await pause(200);
            equal(atEnd(), true);
            // reload
"""
            + self.PLACE
            + """
            await until(() => top(59));
            equal(atEnd(), true);
        """
        )

    def test_you_can_scroll_select_and_copy_while_code_is_being_written(self):
        wide = "x = " + "1 + " * 200 + "1"
        self.model.steps = [
            unfinished(f"```python\n{wide}\n" + "y = 2\n" * 60, more="z = 3\n")
        ]
        self.check(
            self.PLACE
            + """
            let copied;
            Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => (copied = text) } });
            const swipe = (by, times) => webkit.messageHandlers.trackpad.postMessage({ x: 640, y: 300, by, times });
            send("Go");
            const code = await until(() => $(".prose pre")), place = () => Math.round(code.getBoundingClientRect().top);
            await until(atEnd);
            const before = place();
            await swipe(4, 25);
            equal([place() > before + 60, atEnd()], [true, false]);
            const still = place(), length = code.textContent.length;
            code.scrollLeft = 90;
            getSelection().selectAllChildren(code.querySelector(".hljs-number"));
            await until(() => code.textContent.length > length + 200);
            equal([place(), code.isConnected, code.scrollLeft, getSelection().toString()], [still, true, 90, "1"]);
            await press("Copy");
            await until(() => copied?.startsWith("x = 1") && copied.length > length);
            await swipe(-300, 60);
            await pause(300);
            equal(atEnd(), true);
        """
        )

    def test_half_typed_markdown_never_flashes_by(self):
        text = "Use:\n\n```sh\nls\n```\n\nThen **bold** and `code`:\n\n~~~js\n1\n~~~\n"
        self.model.steps = [slowly(text)]
        self.check(
            """
            const seen = new Set();
            new MutationObserver(() => seen.add($(".prose")?.innerText)).observe($("#thread"), { subtree: true, childList: true, characterData: true });
            send("Go");
            await settled();
            equal([...seen].filter((text) => /[`~*]/.test(text)), []);
            equal(all(".prose .code header").map((h) => h.firstChild.textContent), ["sh", "js"]);
        """
        )

    def test_dictated_words_are_reworded_and_can_be_put_back(self):
        self.check(
            """
            const hear = (text, done = false, problem = "") => localChat.heard({ text, done, problem });
            type("Please:");
            localChat.dictate();
            equal($("#mic").getAttribute("aria-pressed"), "true");
            hear("um so like fix");
            equal($("#prompt").value, "Please: um so like fix");
            hear("um so like fix the uh test", true);
            await until(() => $("#prompt").value === "Please: Fix the failing test.");
            await press("Use my words");
            equal($("#prompt").value, "Please: um so like fix the uh test");
            type("");
            $("#mic").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
            all("#menu button")[1].click();
            localChat.dictate();
            hear("um exactly this", true);
            await new Promise((done) => setTimeout(done, 200));
            equal($("#prompt").value, "um exactly this");
            localChat.dictate();
            hear("", true, "Allow the microphone.");
            equal($("#notice").textContent.includes("Allow the microphone."), true);
            equal(all(".message").length, 0);
        """
        )

    def test_copy_stays_in_reach_in_a_long_block(self):
        self.model.steps = [say("```sh\nls\n```\n\n```md\n" + "A line\n" * 90 + "```")]
        self.check(
            self.PLACE
            + """
            let copied;
            Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => (copied = text) } });
            send("Go");
            await settled();
            await pause(150);
            scroller.scrollTop -= 600;
            await pause(100);
            const copy = all(".code .copy")[1].getBoundingClientRect(), view = scroller.getBoundingClientRect();
            equal([copy.top >= view.top, copy.bottom < view.top + 60], [true, true]);
            document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "C", metaKey: true, shiftKey: true, bubbles: true }));
            equal(copied.split("\\n").length, 90);
        """
        )

    def test_a_search_result_opens_at_the_words(self):
        chat = self.long_chat("Long")
        self.store.save_message(
            self.store.messages(chat)[3]
            | {"parts": [{"type": "text", "text": "The **heron** nests in reeds."}]}
        )
        self.long_chat("Other")
        self.check(
            self.PLACE
            + """
            $("#search").value = "heron";
            $("#search").dispatchEvent(new Event("input"));
            await until(() => all(".chat-row").length === 1);
            $(".chat-row a").click();
            const word = await until(() => $(".prose strong"));
            await pause(200);
            const { top: y, bottom } = word.getBoundingClientRect(), view = scroller.getBoundingClientRect();
            equal([y > view.top, bottom < view.bottom], [true, true]);
            equal([...CSS.highlights.get("found")].map(String), ["heron"]);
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
