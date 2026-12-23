"""The page keeps still: what is on screen moves only when you move it."""

import threading

from .support import call, say, slowly
from .test_ui import PageTestCase

WATCHING = """
const gap = () => { const s = $("#scroller"); return Math.round(s.scrollHeight - s.scrollTop - s.clientHeight); };
/** Everything `look` returned, whenever the conversation changed. */
const watch = (look) => {
  const seen = [];
  const note = () => { const now = look(); if (now !== undefined && now !== seen.at(-1)) seen.push(now); };
  new MutationObserver(note).observe($("#thread"), { subtree: true, childList: true, characterData: true, attributes: true });
  return seen;
};
"""


class MotionTest(PageTestCase):
    def check(self, script: str) -> None:
        super().check(WATCHING + script)

    def test_typing_several_lines_does_not_move_the_chat(self):
        self.model.steps = [say("\n\n".join(f"Line {n}" for n in range(60)))]
        self.check(
            """
            send("Go");
            await settled();
            type("1\\n2\\n3\\n4\\n5");
            await pause(100);
            equal(gap() < 2, true);
            for (const text of ["1\\n2\\n3\\n4\\n5a", "1\\n2\\n3\\n4\\n5ab"]) {
              type(text);
              await pause(100);
              equal([gap() < 2, $("#to-bottom").hidden], [true, true]);
            }
        """
        )

    def test_a_line_that_is_swapped_for_another_does_not_stop_the_following(self):
        self.model.steps = [say("\n\n".join(f"Line {n}" for n in range(60)))]
        self.check(
            """
            send("Go");
            await settled();
            await until(() => gap() < 2);
            const line = $("#thread").appendChild(document.createElement("div"));
            line.style.height = "25px";
            await until(() => gap() < 2);
            await pause(50);
            line.style.height = "5px";
            $("#scroller").scrollTop; // The page is measured before the next line is there.
            line.style.height = "25px";
            equal(gap() > 2, true, "it was pulled up");
            await pause(50);
            line.style.height = "300px";
            await pause(100);
            equal([gap() < 2, $("#to-bottom").hidden], [true, true]);
        """
        )

    def test_a_reply_only_grows_while_commands_run(self):
        self.model.steps = [
            call(("run_command", {"command": "seq 40; sleep 0.3"})),
            say("Counted."),
        ]
        chat = self.store.create_chat({"folder": str(self.folder), "auto": True})
        self.store.update_chat(chat["id"], title="Counting")
        self.check(
            """
            (await until(() => $(".chat-row a"))).click();
            await until(() => $("#title").textContent === "Counting");
            const heights = watch(() => $(".assistant")?.offsetHeight);
            send("Go");
            await settled();
            await pause(50);
            equal(heights.filter((height, at) => height < heights[at - 1] - 1), []);
            equal(all(".step .output").at(-1).textContent.startsWith("1\\n2\\n"), true);
        """
        )

    def test_the_status_keeps_pulsing_when_it_is_repeated(self):
        self.model.hold = threading.Event()
        self.addCleanup(self.model.hold.set)
        self.model.steps = [say("Hi")]
        chat = self.store.create_chat()["id"]
        self.store.update_chat(chat, title="A")
        self.store.add_message(chat, "user", [{"type": "text", "text": "Go"}])
        reply = self.app.engine.start(chat)
        repeat = threading.Event()
        self.addCleanup(repeat.set)

        def say_again() -> None:
            while not repeat.wait(0.05):
                reply._say("Loading the model")

        threading.Thread(target=say_again, daemon=True).start()
        self.check(
            """
            (await until(() => $(".chat-row a"))).click();
            const status = await until(() => $(".status .name"));
            await until(() => status.textContent === "Loading the model");
            await pause(400);
            equal(status.isConnected, true);
        """
        )

    def test_a_numbered_list_with_gaps_is_one_list_from_the_start(self):
        self.model.steps = [slowly("Step:\n\n1. One\n\n2. Two\n\n3. Three\n\nDone.")]
        self.check(
            r"""
            const loose = watch(() => all(".prose > div > p").map((p) => p.textContent).find((text) => /^\d/.test(text)));
            send("Go");
            await settled();
            equal(loose, []);
            equal([all(".prose ol").length, all(".prose li").length], [1, 3]);
        """
        )

    def test_long_code_keeps_its_colours(self):
        code = "\n\n".join(f"def f{n}():\n    return {n}" for n in range(1500))
        self.model.steps = [say(f"```python\n{code}\n```")]
        self.check(
            """
            send("Go");
            await settled();
            equal($(".code pre").textContent.length > 40000, true);
            equal(all(".code .hljs-keyword").length, 3000);
        """
        )

    def test_a_link_with_its_address_at_the_end_works(self):
        self.model.steps = [
            say("See [the docs][1].\n\nMore words.\n\n[1]: https://a.com/docs")
        ]
        self.check(
            """
            send("Go");
            await settled();
            equal($(".prose a").href, "https://a.com/docs");
            equal($(".prose").textContent.includes("["), false);
        """
        )
