"""Clicks through every control: chips, menus, dialogs, buttons and shortcuts."""

import time
from itertools import count
from unittest.mock import patch

from localchat import config
from localchat.server import Handler

from .support import call, say, slowly
from .hub import Hub
from .test_downloads import FILES
from .test_ui import PageTestCase

MORE_HELPERS = """
const option = (label) => all("#menu button").find((b) => b.textContent.startsWith(label));
const choose = (label) => ($("#chat-menu").click(), option(label).click());
const key = (name, held = {}) => (document.activeElement ?? document.body).dispatchEvent(
  new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true, ...held }));
const command = { metaKey: true };
let copied;
Object.defineProperty(navigator, "clipboard", { value: { writeText: async (text) => (copied = text) } });
"""


def late(path: str | tuple[str, ...], seconds: float, times: int = 1000):
    """The first `times` answers for `path` take a while."""
    answer, asked = Handler.do_GET, count()

    def do_GET(handler):
        if handler.path.startswith(path) and next(asked) < times:
            time.sleep(seconds)
        answer(handler)

    return patch.object(Handler, "do_GET", do_GET)


def when_asked(path: str, act):
    """The page can tell the test something by asking for `path`."""
    answer = Handler.do_GET

    def do_GET(handler):
        if handler.path == path:
            act()
        answer(handler)

    return patch.object(Handler, "do_GET", do_GET)


class Clicking(PageTestCase):
    def check(self, script: str) -> None:
        super().check(MORE_HELPERS + script)


class ControlsTest(Clicking):
    def test_effort_and_web(self):
        self.check(
            """
            for (const label of ["Fast", "Deep", "Balanced"]) {
              $("#effort").click();
              option(label).click();
              await until(() => $("#effort").textContent.includes(label), label);
              equal($("#menu").hidden, true);
            }
            const web = () => $("#web").getAttribute("aria-pressed");
            const before = web();
            $("#web").click();
            await until(() => web() !== before, "web switched");
        """
        )

    def test_menus_work_with_the_keyboard_and_close_when_you_click_away(self):
        self.check(
            """
            $("#effort").click();
            const first = document.activeElement;
            key("ArrowDown");
            equal(document.activeElement !== first, true);
            key("Escape");
            equal([$("#menu").hidden, document.activeElement.id], [true, "effort"]);
            $("#effort").click();
            document.body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
            equal($("#menu").hidden, true);
        """
        )

    def test_a_folder_is_chosen_left_and_checked(self):
        self.check(
            f"""
            const use = async (path) => {{
              $("#folder").click();
              $("#answer").value = path;
              await press("Use folder");
            }};
            $("#folder").click();
            await press("Cancel");
            equal($("#auto").hidden, true);
            await use("{self.folder}");
            await until(() => $("#folder").textContent.includes("project"));
            $("#auto").click();
            await until(() => $("#auto").textContent === "Doesn’t ask");
            $("#auto").click();
            await until(() => $("#auto").textContent === "Asks first");
            send("Hi");
            await settled();
            $("#folder").click();
            option("Stop using").click();
            await until(() => $("#auto").hidden);
            await use("/no/such/place");
            await until(() => !$("#notice").hidden, "a bad folder is explained");
        """
        )

    def test_the_chat_menu(self):
        self.model.steps = [say("All **fine**")]
        self.check(
            """
            const title = () => $("#title").textContent;
            const rename = (text, how) => {
              choose("Rename");
              $("#title").textContent = text;
              $("#title").focus();
              key(how);
            };
            equal($("#chat-menu").hidden, true);
            send("Hi");
            await settled();
            await until(() => title() === "A short title");
            rename("Mine", "Enter");
            await until(() => $(".chat-row a").title === "Mine");
            rename("Never mind", "Escape");
            await until(() => title() === "Mine");

            choose("Copy as Markdown");
            await until(() => copied);
            equal(copied, "# Mine\\n\\n## You\\n\\nHi\\n\\n## Local Chat\\n\\nAll **fine**\\n");
            let saved;
            HTMLAnchorElement.prototype.click = function () { saved = this.download; };
            choose("Export");
            equal(saved, "Mine.md");

            choose("Archive");
            await until(() => !$(".chat-row"));
            await press("Undo");
            await until(() => $(".chat-row"));
        """
        )

    def test_sharing_your_chats_with_ai_apps(self):
        self.check(
            """
            send("Hi");
            await settled();
            const shared = async () => (await (await fetch("/api/state")).json()).agents;
            const offers = (label) => until(() => ($("#chat-menu").click(), option(label)));
            equal(await shared(), false);
            (await offers("Let AI apps use all my chats")).click();
            await offers("Keep my chats from AI apps");
            equal(await shared(), true);
            await press("Undo");
            (await offers("Let AI apps use all my chats")).click();
            (await offers("Keep my chats from AI apps")).click();
            await offers("Let AI apps use all my chats");
            equal(await shared(), false);
        """
        )

    def test_deleting_for_good_asks_first(self):
        chat = self.store.create_chat()["id"]
        self.store.delete_chat(chat)
        self.check(
            """
            $("#shelf").click();
            const forever = () => $(".chat-row [title^='Delete now']");
            (await until(forever)).click();
            await press("Close");
            equal(all(".chat-row").length, 1);
            forever().click();
            await press("Delete now");
            await until(() => !$(".chat-row"));
        """
        )

    def test_the_welcome_page_the_model_menu_and_the_search_key(self):
        for name in ("Alpha-7B-Q4_K_M", "Beta-9B-Q4_K_M"):
            (config.MODELS / f"{name}.gguf").touch()
        self.check(
            """
            await until(() => $("#welcome-title").textContent === "What are you working on?");
            const [folder, image, find] = all("#starters button");
            find.click();
            await until(() => $("#prompt").value.startsWith("Find the best"));
            folder.click();
            await press("Cancel");
            let picking = 0;
            $("#file").addEventListener("click", (event) => (event.preventDefault(), picking++));
            image.click();
            $("#attach").click();
            equal(picking, 2);

            $("#model").click();
            await until(() => !$("#menu").hidden);
            const names = all("#menu button").map((b) => b.firstChild.textContent);
            equal(names, ["Alpha 7B", "Beta 9B", "Add a model…"]);
            option("Add a model").click();
            await until(() => $("#dialog").open);
            equal(all("#dialog a").every((a) => a.target === "_blank"), true);
            await press("Close");

            localChat.addSearchKey();
            equal($("#answer").type, "password");
            await press("Cancel");
        """
        )

    def test_a_model_that_cannot_see_says_so(self):
        self.model.vision = False
        self.check(
            """
            await until(() => $("#attach").disabled);
            $("#file").addEventListener("click", () => { throw new Error("Asked for an image"); });
            all("#welcome button")[1].click();
            equal($("#notice span").textContent, "Qwen Test cannot see images");
            await press("Dismiss");
            equal($("#notice").hidden, true);
        """
        )

    def test_shortcuts(self):
        self.model.steps = [say("First\n\n```py\na = 1\n```"), say("Second")]
        self.check(
            """
            send("Hi");
            await settled();
            key("C", { ...command, shiftKey: true });
            await until(() => copied?.trim() === "a = 1", "the code was copied");
            send("Again");
            await until(() => all(".retry").length === 2);
            key("C", { ...command, shiftKey: true });
            await until(() => copied === "Second", "the reply was copied");

            $("#prompt").focus();
            key("ArrowUp");
            equal($("#prompt").value, "Again");
            key("n", command);
            await until(() => $("#title").textContent === "New chat");
            key("k", command);
            equal(document.activeElement.id, "search");
            $("#search").value = "Hi";
            $("#search").dispatchEvent(new Event("input"));
            await until(() => $(".chat-row small"));
            key("Escape");
            await until(() => !$(".chat-row small"), "Escape clears the search");

            const hidden = () => document.body.classList.contains("no-sidebar");
            key("s", { ...command, ctrlKey: true });
            equal(hidden(), true);
            $("#show-sidebar").click();
            equal(hidden(), false);
            await tap(".chat-row a");
            await until(() => $("#title").textContent === "A short title");
            key("a", { ...command, ctrlKey: true });
            await until(() => !$(".chat-row"), "archived");
        """
        )

    def test_buttons_under_messages_and_the_menu_of_a_chat(self):
        self.model.steps = [say("One"), say("Two"), say("Three")]
        self.check(
            """
            const answered = (text) => until(
              () => $(".retry") && $(".assistant .prose").textContent.trim() === text, text);
            const long = "word ".repeat(900).trim();
            send(long);
            await answered("One");
            $(".show-all").click();
            await press("Retry");
            await answered("Two");
            await press("Edit");
            equal($("#prompt").value, long);
            send("Short");
            await answered("Three");
            equal([all(".user").length, all(".assistant").length], [1, 1]);

            $(".chat-row").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
            equal(all("#menu button").map((b) => b.textContent), ["Archive", "Delete"]);
            option("Archive").click();
            await until(() => !$(".chat-row"));
        """
        )

    def test_a_question_does_not_take_the_keyboard_and_return_allows_it(self):
        self.model.steps = [
            call(("run_command", {"command": "echo ran"})),
            say("Done"),
        ]
        options = {"folder": str(self.folder)}
        self.store.update_chat(self.store.create_chat(options)["id"], title="A")
        self.check(
            """
            (await until(() => $(".chat-row a"))).click();
            await until(() => $("#title").textContent === "A");
            send("Go");
            $("#search").focus();
            await until(() => $(".approval"));
            await new Promise((resolve) => setTimeout(resolve, 100));
            equal(document.activeElement.id, "search");
            $("#prompt").focus();
            key("Enter");
            await settled();
            equal(all(".step .output").at(-1).textContent, "ran");
        """
        )

    def test_only_the_last_reply_can_be_retried(self):
        self.model.steps = [say("One"), say("Two")]
        self.check(
            """
            send("First");
            await settled();
            send("Second");
            await until(() => all(".assistant").length === 2);
            await settled();
            equal(all(".retry").map((b) => b.offsetWidth > 0), [false, true]);
        """
        )

    def test_a_name_is_kept_when_you_go_to_a_new_chat(self):
        self.store.update_chat(self.store.create_chat()["id"], title="Old")
        self.check(
            """
            (await until(() => $(".chat-row a"))).click();
            await until(() => $("#title").textContent === "Old");
            choose("Rename");
            $("#title").textContent = "Better";
            key("n", command);
            await until(() => $(".chat-row a").title === "Better");
            equal($("#title").textContent, "New chat");
        """
        )

    def test_the_title_leaves_room_for_the_window_buttons(self):
        self.check(
            """
            document.documentElement.classList.add("native");
            const start = () => $("#title").getBoundingClientRect().left;
            if (!document.body.classList.contains("no-sidebar")) $("#hide-sidebar").click();
            await until(() => document.body.classList.contains("no-sidebar"));
            equal([start() >= 84, $("#show-sidebar").getBoundingClientRect().left >= 84], [true, true]);
        """
        )

    def test_searching_and_picking_with_the_keyboard(self):
        for title in ("Zebra", "Newest"):
            self.store.update_chat(self.store.create_chat()["id"], title=title)
        self.check(
            """
            await until(() => all(".chat-row").length === 2);
            $("#search").focus();
            $("#search").value = "Zebra";
            $("#search").dispatchEvent(new Event("input"));
            key("Enter");
            await until(() => $("#title").textContent === "Zebra");
            $("#search").value = "";
            $("#search").dispatchEvent(new Event("input"));
            await until(() => all(".chat-row").length === 2);
            $(".chat-row a").dispatchEvent(new MouseEvent("click", { metaKey: true, bubbles: true, cancelable: true }));
            equal(all(".chat-row.picked").length, 1);
            key("Escape");
            equal(all(".chat-row.picked").length, 0);
        """
        )

    def test_return_opens_what_you_searched_for_before_the_list_shows_it(self):
        for title in ("Zebra", "Newest"):
            self.store.update_chat(self.store.create_chat()["id"], title=title)
        with late("/api/chats?", 0.3):
            self.check(
                """
                await until(() => all(".chat-row").length === 2);
                $("#search").focus();
                $("#search").value = "Zebra";
                $("#search").dispatchEvent(new Event("input"));
                key("Enter");
                await until(() => $("#title").textContent === "Zebra");
            """
            )


class GettingAModelTest(Clicking):
    """What someone sees the first time."""

    def setUp(self) -> None:
        super().setUp()
        self.hub = Hub(self, FILES)
        self.model.missing = True

    def test_one_click_downloads_a_model_and_the_app_is_ready(self):
        self.hub.hold_at = 5000  # However slow this Mac is, the page sees it half done.
        with when_asked("/go-on", self.hub.go_on.set):
            self.check(
                """
                await until(() => $("#setup .primary"));
                equal($("#welcome-title").textContent, "Welcome to Local Chat");
                equal([$("#starters").hidden, $("#notice").hidden], [true, true]);
                equal(all("#setup .primary").length, 1);
                equal(all("#maker a").map((link) => link.href), ["https://www.chrisrusselljr.com/", "https://x.com/chrisrusselljr"]);
                equal($("#maker").getBoundingClientRect().height > 0, true, "who made it shows");
                $("#setup .primary").click();
                const bar = await until(() => $("#setup progress"));
                await until(() => bar.value > 0.2 && bar.value < 1, "progress moves");
                fetch("/go-on");
                equal($("#setup .amount").textContent.includes("GB"), true);
                await until(() => $("#setup").hidden, "chat is ready");
                equal([$("#starters").hidden, $("#welcome-title").textContent], [false, "What are you working on?"]);
                equal($("#maker").hidden, true, "and leaves once you can chat");
                equal([document.activeElement.id, $("#toast").hidden], ["prompt", true]);
            """
            )

    def test_a_late_list_does_not_replace_a_download_in_progress(self):
        self.hub.delay = 1
        with late("/api/models/suggested", 4, times=1):  # The app looks every 3 s.
            self.check(
                """
                const { models } = await (await fetch("/api/models/suggested")).json();
                const { link } = models.find((model) => model.best);
                await fetch("/api/download", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ link, label: "" }) });
                await until(() => $("#setup progress"));
                await pause(2000);
                equal(Boolean($("#setup progress")), true, "still shown");
            """
            )

    def test_a_download_can_be_cancelled_and_a_problem_continued(self):
        self.hub.delay = 0.5
        self.check(
            """
            await until(() => $("#setup .primary"));
            $("#setup .primary").click();
            await until(() => $("#setup progress"));
            await press("Cancel");
            await until(() => $("#setup details"), "the choice is back");
        """
        )
        self.hub.delay = 0
        self.hub.wrong_checksum = True
        self.check(
            """
            await until(() => $("#setup .primary"));
            $("#setup .primary").click();
            await until(() => $("#setup [role=alert]")?.textContent.includes("damaged"));
            equal(button("Continue") !== undefined, true);
        """
        )

    def test_a_mac_that_cannot_run_models_says_so_instead(self):
        with patch(
            "localchat.hardware.check.problem", return_value="No graphics chip."
        ):
            self.check(
                """
                await until(() => $("#setup [role=alert]")?.textContent === "No graphics chip.");
                equal($("#setup .primary"), null);
            """
            )

    def test_a_small_model_starts_on_fast_until_you_choose(self):
        self.model.missing = False
        self.model.small = True
        self.check(
            """
            const effort = () => $("#effort").textContent;
            await until(() => effort() === "Fast");
            $("#effort").click();
            option("Balanced").click();
            await until(() => effort() === "Balanced");
            // reload
            await until(() => $("#model").dataset.state === "ready");
            equal($("#effort").textContent, "Balanced");
        """
        )

    def test_a_search_key_is_offered_after_a_search_only(self):
        self.model.missing = False
        self.model.steps = [
            say("Hello"),
            call(("web_search", {"query": "x"})),
            slowly("Found it, and this is what it says. " * 5),
        ]
        with patch("localchat.tools.web.bing", return_value="No results."):
            self.check(
                """
                send("Hi");
                await settled();
                equal($("#notice").hidden, true);
                send("Search for x");
                await until(() => $("#notice").textContent.includes("free key"));
            """
            )

    def test_a_reply_that_ended_before_the_page_followed_it_still_counts(self):
        self.model.missing = False
        self.model.steps = [call(("web_search", {"query": "x"})), say("Found it.")]
        chats = tuple(f"/api/chats/{digit}" for digit in "0123456789abcdef")
        with patch("localchat.tools.web.bing", return_value="No results."):
            with late(chats, 0.6):
                self.check(
                    """
                    send("Search for x");
                    await until(() => $("#notice").textContent.includes("free key"));
                """
                )

    def test_a_slow_model_is_explained_once(self):
        self.model.missing = False
        slow = say("Hello " * 100)
        slow[-1]["timings"]["predicted_ms"] = 5000
        self.model.steps = [(time.sleep(0.003) or c for c in slow) for _ in range(2)]
        self.check(
            """
            send("Hi");
            await until(() => $("#notice").textContent.includes("heavy for this Mac"));
            await press("Choose one");
            await until(() => $("#dialog .picker .primary"));
            await press("Close");
            send("Again");
            await until(() => all(".assistant").length === 2);
            await settled();
            equal($("#notice").hidden, true);
        """
        )

    def test_a_pasted_link_offers_its_sizes(self):
        self.model.missing = False
        self.check(
            """
            $("#model").click();
            await until(() => !$("#menu").hidden);
            option("Add a model").click();
            const details = await until(() => $("#dialog details"));
            details.open = true;
            $("#dialog input").value = "nonsense";
            button("Find").click();
            await until(() => $("#dialog .problem")?.textContent.includes("huggingface.co"));
            $("#dialog input").value = "https://huggingface.co/owner/test-GGUF";
            button("Find").click();
            const select = await until(() => $("#dialog select"));
            equal([select.options.length, select.value], [3, "Q4_K_M"]);
            const licence = $("#dialog .sizes a");
            equal([licence.textContent, licence.href.endsWith("/owner/test-GGUF")], ["mit", true]);
            select.value = "Q2_K";
            all("#dialog .sizes button")[0].click();
            await until(() => $("#toast").textContent.includes("is ready"), "it says so");
            equal($("#dialog").open, false);
        """
        )


class InTheAppTest(PageTestCase):
    """What the Mac app does itself, through its own bridge."""

    native = True

    def test_the_version_shows_and_a_click_checks_for_a_newer_one(self):
        self.check(
            """
            const version = await until(() => $("#version:not([hidden])"));
            equal(version.textContent, "1.1");
            version.click();
            equal(sent.at(-1).action, "checkForUpdates");
        """
        )

    def test_a_newer_version_shows_until_checking_is_turned_off(self):
        self.check(
            """
            const app = webkit.messageHandlers.app;
            const post = app.postMessage;
            let newer = "1.2";
            app.postMessage = async (message) => {
              await post(message);
              return message.action === "newerVersion" ? newer : null;
            };
            const update = $("#update");
            await until(() => sent.some(({ action }) => action === "newerVersion"), "it asks by itself");
            equal(update.hidden, true);
            await localChat.lookForUpdate();
            equal([update.hidden, update.textContent], [false, "Local Chat 1.2 is available"]);
            update.click();
            equal(sent.at(-1).action, "checkForUpdates");
            newer = null;
            await localChat.lookForUpdate();
            equal(update.hidden, true);
        """
        )

    def test_formatted_text_goes_through_the_app(self):
        self.model.steps = [say("Some **bold** words")]
        self.check(
            """
            const copies = () => sent.filter(({ action }) => action === "copy").map(({ html, text }) => [html.includes("<strong>bold</strong>"), text]);
            send("Hi");
            await settled();
            await press("Copy");
            equal(copies(), [[true, "Some bold words"]]);
            getSelection().selectAllChildren($(".prose"));
            const clipboardData = new DataTransfer();
            $(".prose").dispatchEvent(new ClipboardEvent("copy", { clipboardData, bubbles: true }));
            await until(() => copies().length === 2);
            equal(copies()[1], [true, "Some bold words"]);
        """
        )
