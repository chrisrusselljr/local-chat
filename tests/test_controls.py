"""Clicks through every control: chips, menus, dialogs, buttons and shortcuts."""

from localchat import config

from .support import call, say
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


class ControlsTest(PageTestCase):
    def check(self, script: str) -> None:
        super().check(MORE_HELPERS + script)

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
            const [folder, image, find] = all("#welcome button");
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
            $(".chat-row a").click();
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


class InTheAppTest(PageTestCase):
    """The Mac app does the copying itself, through its own bridge."""

    native = True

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
