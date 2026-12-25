"""The interface, driven in the same web engine the Mac app uses."""

import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from .support import call, cut, say, slowly, think, unfinished
from localchat.server import Handler

from .test_server import ServerTestCase

ROOT = Path(__file__).parent.parent
RUNNER = ROOT / "build/webview"
HELPERS = """
const $ = (selector) => document.querySelector(selector);
const all = (selector) => [...document.querySelectorAll(selector)];
const until = async (check, what = check) => {
  let problem = "";
  for (const end = Date.now() + 5000; Date.now() < end; ) {
    try {
      const value = check();
      if (value) return value;
      problem = "";
    } catch (error) {
      problem = ` (${error.message})`; // What it looks at may not be there yet.
    }
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  throw new Error("Never happened: " + what + problem);
};
const button = (label) => all("button").findLast((b) => b.textContent.trim() === label);
/** Click it once it is there: the list of chats loads apart from the conversation. */
const tap = async (selector) => (await until(() => $(selector), selector)).click();
const press = async (label) => (await until(() => button(label), label)).click();
const type = (text) => {
  $("#prompt").value = text;
  $("#prompt").dispatchEvent(new Event("input"));
};
const send = (text) => (type(text), $("#composer").requestSubmit());
/** At least `ms`, and until the page has been drawn again, however slow this Mac is. */
const pause = async (ms) => {
  await new Promise((resolve) => setTimeout(resolve, ms));
  await new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(drawn)));
};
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
class PageTestCase(ServerTestCase):
    """Runs scripts in the real interface, in the web engine the app uses."""

    native = False  # As if inside the Mac app: what it is asked to do lands in `sent`.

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
                env=os.environ | ({"AS_APP": "yes"} if self.native else {}),
                capture_output=True,
                text=True,
                timeout=15,
            )
        self.assertEqual(result.returncode, 0, result.stdout)


class InterfaceTest(PageTestCase):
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

    def test_waiting_for_something_that_is_not_there_yet(self):
        self.check(
            """
            setTimeout(() => document.body.append(Object.assign(document.createElement("i"), { id: "later", title: "Here" })), 200);
            await until(() => $("#later").title === "Here");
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

    def test_a_chat_you_click_opens_even_as_the_reply_ends(self):
        other = self.store.create_chat()["id"]
        self.store.update_chat(other, title="Other")
        answer = Handler.do_GET

        def slowly(handler):
            time.sleep({"events": 0.3, other: 0.9}.get(handler.path.split("/")[-1], 0))
            answer(handler)

        with patch.object(Handler, "do_GET", slowly):
            self.check(
                """
                await until(() => $('.chat-row a[title="Other"]'));
                send("First");
                await until(() => $("#send[data-stops]"));
                $('.chat-row a[title="Other"]').click();
                await until(() => $("#title").textContent === "Other");
            """
            )

    def test_a_late_answer_does_not_put_a_sent_message_back_in_the_queue(self):
        self.model.steps = [unfinished("Half"), unfinished("Urgent answer")]
        send_now = self.app.engine.send

        def slowly(chat, item, when=""):
            answer = send_now(chat, item, when)
            time.sleep(0.6 if when == "first" else 0)
            return answer

        self.app.engine.send = slowly
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            const queue = () => all(".queued span").map((span) => span.textContent);
            send("First");
            await until(() => $(".assistant .prose")?.textContent.trim() === "Half");
            type("Second"); key();
            await until(() => queue().length === 1);
            type("Urgent"); key({ metaKey: true });
            await until(() => $(".assistant:last-child .prose")?.textContent.trim() === "Urgent answer");
            await pause(900);
            equal(queue(), ["Next: Second"]);
            equal(all(".user .bubble").map((b) => b.textContent), ["First", "Urgent"]);
        """
        )

    def test_an_image_stays_out_of_the_chat_you_went_to(self):
        other = self.store.create_chat()["id"]
        self.store.update_chat(other, title="Other")
        self.check(
            """
            const real = window.fetch;
            let arrive;
            const arrived = new Promise((resolve) => (arrive = resolve));
            let asked = false;
            window.fetch = async (url, options) => {
              const answer = await real(url, options);
              if (url === "/api/images") { asked = true; await arrived; }
              return answer;
            };
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = 8;
            canvas.getContext("2d").fillRect(0, 0, 8, 8);
            const picture = await new Promise((done) => canvas.toBlob(done));
            const drop = () => {
              const dataTransfer = new DataTransfer();
              dataTransfer.items.add(new File([picture], "a.png", { type: "image/png" }));
              document.dispatchEvent(new DragEvent("drop", { dataTransfer, bubbles: true }));
            };
            drop();
            await until(() => asked, "the upload");
            (await until(() => $('.chat-row a[title="Other"]'))).click();
            await until(() => $("#title").textContent === "Other");
            arrive();
            await pause(200);
            equal(all(".attachment").length, 0);
            drop();
            await until(() => all(".attachment").length === 1, "a picture for this chat");
        """
        )

    def test_a_message_you_remove_leaves_the_queue_as_it_moves_on(self):
        self.model.steps = [unfinished("Half"), unfinished("Second answer")]
        remove = self.app.engine.unqueue

        def slowly(chat, item):
            waiting = self.store.chat(chat)["queue"]
            if len(waiting) == 2 and item == waiting[1]["id"]:
                self.app.engine.send_first(chat, waiting[0]["id"])
                time.sleep(0.5)
            return remove(chat, item)

        self.app.engine.unqueue = slowly
        self.check(
            """
            const queue = () => all(".queued span").map((span) => span.textContent);
            send("First");
            await until(() => $(".assistant .prose")?.textContent.trim() === "Half");
            for (const text of ["Second", "Third"]) {
              const before = queue().length;
              send(text);
              await until(() => queue().length === before + 1);
            }
            all(".queued [title='Don’t send']")[1].click();
            await until(() => $(".assistant:last-child .prose")?.textContent.trim() === "Second answer");
            await until(() => queue().length === 0, "an empty queue");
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
            await until(() => $("#prompt").value === "Second");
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

    def test_a_long_queued_message_stays_as_wide_as_the_message_box(self):
        self.model.steps = [unfinished("Half")]
        self.check(
            """
            const key = () => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
            send("First");
            await until(() => $(".assistant .prose"));
            type("Many words here. ".repeat(40)); key();
            await until(() => all(".queued").length === 1);
            type("x".repeat(600)); key();
            await until(() => all(".queued").length === 2);
            const right = $("#composer").getBoundingClientRect().right;
            equal(all(".queued").map((row) => row.getBoundingClientRect().right), [right, right]);
            equal(all(".queued button").every((b) => b.getBoundingClientRect().right < right), true);
        """
        )

    def test_messages_sent_quickly_all_show_and_are_answered_in_order(self):
        self.model.steps = [unfinished("Half")]
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            send("First");
            await until(() => $(".assistant .prose")?.textContent.trim() === "Half");
            type("Second"); key({ metaKey: true });
            type("Third"); key({ metaKey: true });
            await settled();
            type("Fourth"); key();
            await until(() => all(".user .bubble").length === 4);
            await settled();
            equal(all(".user .bubble").map((b) => b.textContent), ["First", "Second", "Third", "Fourth"]);
            equal(all(".queued").length, 0);
        """
        )
        asked = [m["content"] for m in self.model.requests[-1]["messages"][1:]]
        everything = " ".join(asked)
        places = [everything.index(w) for w in ("First", "Second", "Third", "Fourth")]
        self.assertEqual(places, sorted(places))

    def test_two_waiting_messages_can_both_be_sent_at_once(self):
        self.model.steps = [unfinished("Half")]
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            send("First");
            await until(() => $(".assistant .prose")?.textContent.trim() === "Half");
            type("Second"); key();
            type("Third"); key();
            await until(() => all(".queued").length === 2);
            key({ metaKey: true }); key({ metaKey: true });
            await until(() => !all(".queued").length);
            await settled();
            equal(all(".user .bubble").map((b) => b.textContent), ["First", "Second", "Third"]);
        """
        )
        asked = [m["content"] for m in self.model.requests[-1]["messages"][1:]]
        everything = " ".join(asked)
        self.assertLess(everything.index("Second"), everything.index("Third"))

    def test_quick_messages_in_a_new_chat_stay_in_one_chat(self):
        self.model.steps = [unfinished("Half"), say("Both")]
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            send("First");
            type("Second"); key({ metaKey: true });
            await until(() => $(".assistant:last-child .prose")?.textContent.trim() === "Both");
            equal(all(".user .bubble").map((b) => b.textContent), ["First", "Second"]);
        """
        )
        self.assertEqual(len(self.store.chats()), 1)

    def test_quick_messages_reach_the_chat_you_wrote_them_in(self):
        other = self.store.create_chat()["id"]
        self.store.update_chat(other, title="Other")
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            await tap(".chat-row a[title='Other']");
            await until(() => $("#title").textContent === "Other");
            send("First");
            type("Second"); key({ metaKey: true });
            type("Third"); key({ metaKey: true });
            $("#new-chat").click();
            await pause(1000);
            equal(all(".message").length, 0);
        """
        )
        said = [m for m in self.store.messages(other) if m["role"] == "user"]
        self.assertEqual(
            [m["parts"][0]["text"] for m in said], ["First", "Second", "Third"]
        )
        self.assertEqual(len(self.store.chats()), 1)

    def test_quick_messages_that_fail_all_come_back(self):
        self.check(
            """
            const real = window.fetch;
            window.fetch = async (url, options) => {
              if (options?.method === "POST" && url.endsWith("/messages")) throw new Error("No answer");
              return real(url, options);
            };
            send("First");
            send("Second");
            await until(() => $("#prompt").value === "First\\n\\nSecond", "both back in the box");
        """
        )

    def test_a_reply_that_carries_on_reads_as_one(self):
        plan = ("make_plan", {"steps": ["Look", "Fix"]})
        self.model.steps = [call(plan), cut("The start,"), unfinished("and the rest")]
        self.store.update_chat(
            chat := self.store.create_chat()["id"], options={"folder": str(self.folder)}
        )
        self.store.update_chat(chat, title="Work")
        self.check(
            """
            await tap(".chat-row a[title='Work']");
            await until(() => $("#title").textContent === "Work");
            send("Go");
            await until(() => $(".assistant:last-child .prose")?.textContent.trim() === "and the rest");
            const plans = () => all(".plan").filter((plan) => plan.checkVisibility()).length;
            equal([all(".assistant").length, plans(), all(".outcome").length], [2, 1, 0]);
        """
        )

    def test_the_shortcut_is_shown_next_to_what_it_sends(self):
        self.model.steps = [unfinished("Half"), unfinished("Second answer")]
        self.check(
            """
            const key = (keys) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", ...keys, bubbles: true }));
            const shown = (node) => node?.checkVisibility({ checkVisibilityCSS: true, visibilityProperty: true });
            const hints = () => [shown($("#when")), all(".queued kbd").filter(shown).length];
            type("Nothing is running");
            equal(hints(), [false, 0]);
            send("First");
            await until(() => $(".assistant .prose"));
            equal(hints(), [false, 0]);
            type("Second");
            equal(hints(), [true, 0]);
            key();
            await until(() => all(".queued").length === 1);
            type("Third"); key();
            await until(() => all(".queued").length === 2);
            equal(hints(), [false, 1]);
            type("Fourth");
            equal(hints(), [true, 0]);
            type("");
            key({ metaKey: true });
            await until(() => $(".assistant:last-child .prose")?.textContent.trim() === "Second answer");
            equal(all(".queued span").map((span) => span.textContent), ["Next: Third"]);
            equal(hints(), [false, 1]);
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
            await tap(".chat-row [title^=Delete]");
            await until(() => !$(".chat-row"));
            const above = $("#toast").getBoundingClientRect().bottom <= $("#composer").getBoundingClientRect().top;
            equal(above, true); // Or it hides the buttons.
            await press("Undo");
            await until(() => $(".prose")?.textContent.trim() === "Keep me");
            await tap(".chat-row [title^=Delete]");
            await until(() => !$(".chat-row"));
            $("#shelf").click();
            await until(() => $("#chats h2")?.textContent.startsWith("Deleted"));
            await tap(".chat-row [title^=Delete]");
            await press("Close");
            equal(all(".chat-row").length, 1);
            await tap(".chat-row [title^=Delete]");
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
            await tap(".chat-row [title^=Move]");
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
        const scroller = $("#scroller");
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
            let lowest = place(); // New words move the code up until the swipe is noticed.
            const swiping = swipe(4, 25);
            await until(() => place() > (lowest = Math.min(lowest, place())) + 60);
            await swiping;
            await pause(50);
            equal(atEnd(), false);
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

    def test_a_step_that_changes_size_does_not_lose_the_end(self):
        """A question closes and its output opens, all between two frames."""
        self.model.steps = [say("\n\n".join(f"Line {n}" for n in range(60)))]
        self.check(
            """
            send("Go");
            await settled();
            const frames = () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
            const add = (height) => {
              const box = document.createElement("div");
              box.style.height = height + "px";
              $(".assistant").append(box);
              return box;
            };
            const question = add(200);
            await frames();
            question.remove();
            $("#scroller").scrollHeight; // The page measures itself in between.
            add(240);
            await frames();
            equal($("#to-bottom").hidden, true);
            const { scrollHeight, scrollTop, clientHeight } = $("#scroller");
            equal(scrollHeight - scrollTop - clientHeight < 2, true);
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
            let session;
            const dictate = () => (session = localChat.dictate());
            const hear = (text, done = false, problem = "") => localChat.heard({ session, text, done, problem });
            type("Please:");
            dictate();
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
            dictate();
            hear("um exactly this", true);
            await new Promise((done) => setTimeout(done, 200));
            equal($("#prompt").value, "um exactly this");
            dictate();
            hear("", true, "Allow the microphone.");
            equal($("#notice").textContent.includes("Allow the microphone."), true);
            equal(all(".message").length, 0);
        """
        )

    def test_excited_words_get_an_exclamation_mark(self):
        self.check(
            """
            const { punctuate } = await import("/js/punctuate.js");
            const lines = (text) => text.trim().split("\\n").map((line) => line.trim());
            equal(lines(`
            That's awesome
            Wow, this looks amazing.
            Oh my god
            No way
            Let's go.
            This is so cool
            I love it
            I'm so excited to try this
            Thank you so much
            Yes, it finally works
            What a great idea
            Happy birthday Sam
            Congratulations on the launch
            I'm really excited about this
            This is the best
            You're amazing`).filter((line) => !/[^.]!$/.test(punctuate(line))), []);
            const plain = lines(`
            That's fine.
            Great.
            Nice
            That's not awesome
            This is the amazing one
            Let's go with the second option
            Let's go over it again.
            I love it when the tests are fast but this is slow
            I love this but change the colour
            I can't wait for the build to finish because the train leaves at five today
            No way to do that
            It works
            Thanks
            What a user sees first is the menu
            What a function returns
            Make it awesome
            The wow effect`);
            equal(plain.map(punctuate), plain);
            equal(punctuate("That's awesome. Can you ship it. Do it today."), "That's awesome! Can you ship it? Do it today.");
        """
        )

    def test_question_marks_in_all_sorts_of_sentences(self):
        """Each line is how it should end up. It is dictated without the marks."""
        lines = (ROOT / "tests/questions.txt").read_text().splitlines()
        self.check(
            f"const lines = {json.dumps(lines)};"
            + """
            const { punctuate } = await import("/js/punctuate.js");
            const dictated = (line) => line.replaceAll("? ", ". ").replace(/\\?$/, "");
            equal(lines.filter((line) => punctuate(dictated(line)) !== line), []);
        """
        )

    def test_dictated_questions_get_a_question_mark(self):
        self.check(
            """
            const { punctuate } = await import("/js/punctuate.js");
            const lines = (text) => text.trim().split("\\n").map((line) => line.trim());
            const missed = lines(`
            Can you just improve the dictation of local chat
            How do I do that.
            So like what is the best way to do this
            What about the tests.
            Is it done
            Does this work on my Mac.
            Do you have any ideas
            What time is it in Tokyo
            How many files are there in this folder
            How long does it take to build.
            Which model should I use for coding
            It's broken so how do I fix it
            The build fails can you look at it
            That's the right file, isn't it.
            You can do that, right
            Why is it so slow
            What's the difference between a list and a tuple
            What if I use a dictionary instead
            Okay so are we good
            Um could you explain main.py.
            Where did you put the file
            Who wrote this
            Should I use version 3.5 or 4
            What did you change
            Are there any other options
            How come it fails
            What kind of model is this
            What should I do next
            Hey what happened to my chat
            Have you tested it
            I ran the tests and they pass so what do we do next
            Would it be faster in Rust
            Whose turn is it
            Why does it say that
            How big is it
            What are people saying about it
            `).filter((line) => !punctuate(line).endsWith("?"));
            equal(missed, []);
            const wrong = lines(`
            Do it again.
            Do the same for the other file
            Have the model write a test
            What I want is a list of files.
            When I click it nothing happens
            Which is fine by me
            How it works is a mystery to me
            Fix the bug in main.py and run the tests
            I don't know what to do
            I was wondering if you could help
            Tell me how to install it
            As fast as you can please
            Do this first and then stop
            That is not right
            Turn right
            Show me everything you can do
            Make it so that when you click it opens
            I know what it is
            Explain why the sky is blue
            Let me know when you are done
            Whatever you think is best
            The thing you will need is a key
            Don't change the tests
            Do that and don't stop
            Write a poem about the sea
            I like how it is now
            Tell me what you would do
            How I did it was simple
            Can openers are useful
            `).filter((line) => punctuate(line) !== line);
            equal(wrong, []);
            equal(punctuate("I opened main.py. How do I run it. It uses 3.12."), "I opened main.py. How do I run it? It uses 3.12.");
            equal(punctuate("Is this ok? Yes. Wait! What next"), "Is this ok? Yes. Wait! What next?");
        """
        )

    def test_a_question_mark_is_added_to_your_own_words(self):
        self.check(
            self.DICTATE
            + """
            localStorage.setItem("reword", "no");
            dictate();
            hear("the build fails can you look at it");
            equal($("#prompt").value, "the build fails can you look at it");
            hear("the build fails can you look at it", true);
            equal([$("#prompt").value, state()], ["the build fails can you look at it?", "off"]);
        """
        )

    SUGGEST = """
            const key = (key, options = {}) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...options }));
            const offered = () => $("#composer.suggests") && $("#prompt").placeholder;
            const asked = () => all(".message .bubble").map((bubble) => bubble.textContent);
    """

    def test_return_sends_the_suggested_message(self):
        self.model.guess = "Fix it"
        self.check(
            self.SUGGEST
            + """
            send("Why does it fail?");
            await until(() => offered() === "Fix it");
            key("Enter"); // Meant for something else: it only just appeared.
            key("Enter", { repeat: true });
            equal(asked(), ["Why does it fail?"]);
            type("No");
            type("");
            await pause(450);
            key("Enter");
            equal(offered(), null);
            await until(() => asked()[1] === "Fix it");
            await settled();
        """
        )

    def test_a_suggestion_can_be_edited_ignored_and_turned_off(self):
        self.model.guess = "Fix it"
        self.titled("Other")
        self.check(
            self.SUGGEST
            + """
            send("Why?");
            await until(() => offered() === "Fix it");
            await until(() => $(".chat-row.selected a")?.title === "A short title");
            key("Tab");
            equal($("#prompt").value, "Fix it");
            type("");
            (await until(() => $('.chat-row a[title="Other"]'))).click();
            await until(() => $("#title").textContent === "Other");
            equal(offered(), null);
            (await until(() => $('.chat-row a[title="A short title"]'))).click();
            await until(() => offered() === "Fix it", "it is still there");
            $("#chat-menu").click();
            await press("Stop suggesting messages");
            equal([offered(), $("#prompt").placeholder], [null, "Ask anything"]);
            send("Again");
            await until(() => all(".assistant").length === 2);
            await settled();
            await pause(150);
            equal(offered(), null);
        """
        )

    def test_only_a_suggestion_you_can_see_is_sent(self):
        self.model.guess = "Fix it"
        self.check(
            self.SUGGEST
            + """
            send("Why?");
            await until(offered);
            await pause(450);
            const ignores = async (what) => {
              equal(offered(), null, what);
              key("Enter");
              key("Tab");
              await pause(60);
              equal([asked(), $("#prompt").value.trim()], [["Why?"], ""], what);
            };
            type(" ");
            await ignores("a space");
            type("\\n");
            await ignores("an empty line");
            type("");
            equal(offered(), "Fix it");
            key("ArrowUp");
            await until(() => $("#prompt").value === "Why?");
            type("");
            await ignores("changing an earlier message");
        """
        )

    def test_no_suggestion_beside_a_picture(self):
        self.model.guess = "Fix it"
        self.check(
            self.SUGGEST
            + """
            send("Why?");
            await until(offered);
            const canvas = document.createElement("canvas");
            const picture = await new Promise((done) => canvas.toBlob(done));
            const files = new DataTransfer();
            files.items.add(new File([picture], "a.png", { type: "image/png" }));
            $("#file").files = files.files;
            $("#file").dispatchEvent(new Event("change"));
            await until(() => $(".attachment"));
            await until(() => !offered());
            $(".attachment button").click();
            equal(offered(), "Fix it");
        """
        )

    def test_the_box_grows_for_a_long_suggestion(self):
        self.model.guess = (
            "Refactor authentication middleware, integration tests, configuration "
            "validation and documentation"
        )
        self.check(
            self.SUGGEST
            + """
            const cut = () => $("#prompt").scrollHeight - $("#prompt").clientHeight;
            const usual = $("#prompt").clientHeight;
            send("What is left?");
            await until(offered);
            equal([cut(), $("#prompt").clientHeight > usual], [0, true]);
            send("Something else");
            equal($("#prompt").clientHeight, usual);
        """
        )

    def test_without_asking_first_a_suggestion_is_only_filled_in(self):
        self.model.guess = "Delete the old files"
        chat = self.store.create_chat({"folder": str(self.folder), "auto": True})["id"]
        self.store.update_chat(chat, title="Works alone")
        self.check(
            self.SUGGEST
            + """
            (await until(() => $('.chat-row a[title="Works alone"]'))).click();
            await until(() => $("#title").textContent === "Works alone");
            send("What is old here?");
            await until(offered);
            await pause(450);
            key("Enter");
            await pause(100);
            equal([$("#prompt").value, asked().length], ["Delete the old files", 1]);
        """
        )

    DICTATE = """
            let session;
            const dictate = () => (session = localChat.dictate());
            const hear = (text, done = false) => localChat.heard({ session, text, done, problem: "" });
            const state = () => $("#composer").dataset.dictation;
            const key = (key) => $("#prompt").dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
    """

    def test_dictation_never_overwrites_what_you_typed_or_sent(self):
        self.model.steps = [say("Done")]
        self.check(
            self.DICTATE
            + """
            dictate();
            hear("use the");
            type("use the src/foo.py file");
            hear("use the file");
            equal([$("#prompt").value, state()], ["use the src/foo.py file", "off"]);
            type("");
            dictate();
            hear("fix the test");
            $("#composer").requestSubmit();
            await settled();
            hear("fix the test please", true);
            await pause(100);
            equal([$("#prompt").value, state(), $(".bubble").textContent], ["", "off", "fix the test"]);
        """
        )

    def test_a_dictation_is_not_disturbed_by_the_one_before(self):
        self.reword_slowly(0.4)
        other = self.titled("Other")
        self.check(
            self.DICTATE
            + """
            dictate();
            hear("um old words", true);
            equal(state(), "rewording");
            $('.chat-row a[title="Other"]').click();
            await until(() => $("#title").textContent === "Other");
            const old = session;
            dictate();
            localChat.heard({ session: old, text: "old words", done: true, problem: "" });
            hear("new");
            await pause(600);
            hear("new words");
            equal([$("#prompt").value, state()], ["new words", "listening"]);
        """
        )
        self.assertEqual(self.store.messages(other), [])

    def test_return_does_not_wait_for_the_rewording(self):
        self.reword_slowly(1)
        self.model.steps = [say("Done")]
        self.check(
            self.DICTATE
            + """
            dictate();
            hear("um fix it");
            hear("um fix it", true);
            key("Escape");
            equal([$("#prompt").value, state()], ["um fix it", "off"]);
            type("");
            dictate();
            hear("um fix it", true);
            key("Enter");
            await settled();
            equal([$(".bubble").textContent, $("#prompt").value], ["um fix it", ""]);
        """
        )

    def reword_slowly(self, seconds: float) -> None:
        complete = self.model.complete

        def slow(request, cancel):
            if "Dictated words:" in request["messages"][-1]["content"]:
                for _ in range(int(seconds * 100)):
                    cancel.check()
                    time.sleep(0.01)
            return complete(request, cancel)

        self.model.complete = slow

    def titled(self, title: str) -> str:
        chat = self.store.create_chat()["id"]
        self.store.update_chat(chat, title=title)
        return chat

    SLOWLY = """
            const fetched = window.fetch;
            const delay = (ending, ms) => (window.fetch = async (url, options) => {
              const response = await fetched(url, options);
              if (url.endsWith(ending)) await pause(ms);
              return response;
            });
            const row = (title) => $(`.chat-row a[title="${title}"]`);
            const showing = (title) => until(() => $("#title").textContent === title, title);
            await until(() => row("A"));
    """

    def test_the_chat_clicked_last_is_the_one_that_opens(self):
        slow = self.titled("A")
        self.titled("B")
        self.check(
            self.SLOWLY
            + f'delay("{slow}", 200);'
            + """
            row("A").click();
            row("B").click();
            await showing("B");
            await pause(300);
            equal($("#title").textContent, "B");
        """
        )

    def test_a_message_stays_with_its_chat_when_you_leave_at_once(self):
        first = self.titled("A")
        self.titled("B")
        self.model.steps = [unfinished("Half")]
        self.check(
            self.SLOWLY
            + """
            row("A").click();
            await showing("A");
            send("First");
            await until(() => $(".prose"));
            delay("/messages", 200);
            send("Second");
            row("B").click();
            await showing("B");
            await pause(350);
            equal([all(".queued").length, all(".message").length], [0, 0]);
            row("A").click();
            await until(() => $(".queued span")?.textContent === "Next: Second");
        """
        )
        self.assertEqual(len(self.store.chat(first)["queue"]), 1)

    def test_a_new_chat_does_not_appear_in_the_one_you_went_to(self):
        other = self.titled("A")
        self.model.steps = [say("Answer")]
        self.check(
            self.SLOWLY
            + """
            delay("/messages", 200);
            send("New question");
            row("A").click();
            await showing("A");
            await pause(350);
            equal([all(".message").length, $("#title").textContent], [0, "A"]);
        """
        )
        self.assertEqual(self.store.messages(other), [])

    def test_a_reply_that_moved_on_is_shown_with_its_question(self):
        chat = self.titled("A")
        self.model.hold = threading.Event()
        self.model.steps = [say("One"), unfinished("Two")]
        for text in ("First", "Second"):
            item = {"id": text, "parts": [{"type": "text", "text": text}]}
            self.app.engine.send(chat, item, "next")
        events = Handler._events

        def late(handler, chat_id):
            self.model.hold.set()
            time.sleep(0.3)
            return events(handler, chat_id)

        with patch.object(Handler, "_events", late):
            self.check(
                self.SLOWLY
                + """
                row("A").click();
                await until(() => all(".prose").length === 2);
                equal(all(".bubble").map((b) => b.textContent), ["First", "Second"]);
                equal([$(".queued"), $("#prompt").value], [null, ""]);
            """
            )

    def test_a_match_far_down_a_long_message_is_brought_into_view(self):
        chat = self.titled("A")
        lines = [*(f"line {n}" for n in range(200)), "heron", *["more"] * 20]
        for role, text in (("user", "\n".join(lines)), ("assistant", "Words. " * 900)):
            parts = [{"type": "text", "text": text}]
            self.store.add_message(chat, role, parts, {"status": "done"})
        self.check(
            """
            $("#search").value = "heron";
            $("#search").dispatchEvent(new Event("input"));
            await until(() => $(".snippet") || $(".chat-row small"));
            await tap(".chat-row a");
            await until(() => $(".bubble"));
            await new Promise((done) => setTimeout(done, 150));
            const { top } = [...CSS.highlights.get("found")][0].getBoundingClientRect();
            const view = $("#scroller").getBoundingClientRect();
            equal([top > view.top, top < view.bottom], [true, true]);
        """
        )

    def test_a_block_ends_where_nothing_inside_it_was_closed(self):
        self.model.steps = [say("```text\nName:\n```\nFill it in, then **send** it.")]
        self.check(
            """
            send("Go");
            await settled();
            equal($(".code pre").textContent, "Name:\\n");
            equal($(".prose strong").textContent, "send");
        """
        )

    def test_lists_and_tables_do_not_flash_as_something_else(self):
        self.model.steps = [
            slowly("Items:\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        ]
        self.check(
            """
            const seen = new Set();
            new MutationObserver(() => seen.add($(".prose")?.innerHTML)).observe($("#thread"), { subtree: true, childList: true, characterData: true });
            send("Go");
            await settled();
            equal([...seen].filter((html) => /<h[12]|[|]/.test(html)), []);
            equal([all(".prose li").length, all(".prose td").length], [2, 2]);
        """
        )

    def test_opening_a_chat_has_the_model_read_it(self):
        chat = self.titled("A")
        self.store.add_message(chat, "user", [{"type": "text", "text": "Hi"}])
        self.check(
            self.SLOWLY + 'row("A").click(); await showing("A"); await pause(900);'
        )
        end = time.time() + 5
        while not self.model.warmed_up and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(self.model.warmed_up, 1)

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
            await tap(".chat-row a");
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
