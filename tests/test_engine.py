import threading
import time

from localchat.engine import Busy
from localchat.store import plain_text

from .support import TestCase, call, say, think, tools_in


class ReplyTest(TestCase):
    def test_a_plain_reply_is_streamed_stored_and_named(self):
        engine, chat = self.engine(think("Hmm.") + say("Hello there"))
        reply = self.ask(engine, chat)
        self.assertEqual([p["type"] for p in reply["parts"]], ["thinking", "text"])
        self.assertEqual(reply["meta"]["status"], "done")
        self.assertEqual(engine.store.chat(chat)["title"], "A short title")
        self.assertEqual(engine.store.messages(chat)[-1]["parts"], reply["parts"])

    def test_events_add_up_to_the_finished_message(self):
        engine, chat = self.engine(say("One two three"))
        reply = self.ask(engine, chat)
        parts = self.events[0]["message"]["parts"]
        for event in self.events[1:]:
            if event["type"] == "part":
                parts[event["index"] :] = [event["part"]]
            elif event["type"] == "delta":
                parts[event["index"]]["text"] += event["text"]
        self.assertEqual(parts, reply["parts"])

    def test_someone_who_joins_late_sees_everything(self):
        engine, chat = self.engine(say("Hello"))
        engine.model.hold = threading.Event()
        engine.store.add_message(chat, "user", [{"type": "text", "text": "Hi"}])
        reply = engine.start(chat)
        early = reply.watch()
        engine.model.hold.set()
        while early.get() is not None:
            pass
        late = reply.watch()
        self.assertEqual(plain_text(late.get()["message"]["parts"]), "Hello")
        self.assertIsNone(late.get())

    def test_stopping_keeps_what_was_written_and_still_names_the_chat(self):
        engine, chat = self.engine(say("Never shown"))
        engine.model.hold = threading.Event()
        engine.store.add_message(chat, "user", [{"type": "text", "text": "Hi you"}])
        reply = engine.start(chat)
        self.assertRaises(Busy, engine.start, chat)
        engine.stop(chat)
        self.assertTrue(reply.finished.wait(2))
        self.assertEqual(reply.message["meta"]["status"], "stopped")
        self.assertEqual(engine.store.chat(chat)["title"], "Hi you")

    def test_a_model_problem_is_reported_in_the_chat(self):
        engine, chat = self.engine()
        engine.model.error = "Not enough memory."
        meta = self.ask(engine, chat)["meta"]
        self.assertEqual(
            (meta["status"], meta["error"]), ("error", "Not enough memory.")
        )

    def test_effort_sets_how_much_it_thinks(self):
        for effort, level, limit in (("off", "none", 0), ("deep", "high", 6000)):
            engine, chat = self.engine(say("Ok"), thinking=effort)
            self.ask(engine, chat)
            request = engine.model.requests[0]
            self.assertEqual(request["reasoning_effort"], level)
            self.assertEqual(request["reasoning_budget_tokens"], limit)


class ToolUseTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        (self.folder / "a.txt").write_text("apple\n")

    def start(self, *steps, **options):
        return self.engine(*steps, folder=str(self.folder), **options)

    def test_results_go_back_to_the_model(self):
        engine, chat = self.start(call(("read_file", {"path": "a.txt"})), say("Fruit"))
        reply = self.ask(engine, chat)
        self.assertEqual(plain_text(reply["parts"]), "Fruit")
        last = engine.model.requests[-1]["messages"][-1]
        self.assertEqual(last["role"], "tool")
        self.assertTrue(last["content"].startswith("1\tapple"))

    def test_changes_wait_for_a_yes(self):
        write = {"path": "a.txt", "content": "pear\n"}
        engine, chat = self.start(call(("write_file", write)), say("Saved"))
        reply = self.ask(engine, chat, decide=True)
        self.assertEqual(tools_in(reply)[0]["status"], "done")
        self.assertEqual((self.folder / "a.txt").read_text(), "pear\n")

    def test_a_no_changes_nothing_and_the_model_is_told(self):
        write = {"path": "a.txt", "content": "pear\n"}
        engine, chat = self.start(call(("write_file", write)), say("Understood"))
        reply = self.ask(engine, chat, decide=False)
        self.assertEqual(tools_in(reply)[0]["status"], "denied")
        self.assertEqual((self.folder / "a.txt").read_text(), "apple\n")
        self.assertIn(
            "not to allow", engine.model.requests[-1]["messages"][-1]["content"]
        )

    def test_auto_does_not_ask(self):
        run = {"command": "cat a.txt"}
        engine, chat = self.start(call(("run_command", run)), say("Done"), auto=True)
        self.assertEqual(tools_in(self.ask(engine, chat))[0]["result"], "apple")

    def test_another_chat_can_reply_while_one_waits_for_permission(self):
        engine, waiting = self.start(call(("run_command", {"command": "ls"})))
        engine.store.add_message(waiting, "user", [{"type": "text", "text": "Go"}])
        engine.start(waiting)
        deadline = time.monotonic() + 2
        while engine.active().get(waiting) != "waiting" and time.monotonic() < deadline:
            time.sleep(0.01)
        other = engine.store.create_chat()["id"]
        self.assertEqual(self.ask(engine, other)["meta"]["status"], "done")

    def test_the_same_look_up_twice_is_refused(self):
        look = ("read_file", {"path": "a.txt"})
        engine, chat = self.start(call(look), call(look), say("Ok"))
        tools = tools_in(self.ask(engine, chat))
        self.assertEqual([tool["status"] for tool in tools], ["done", "error"])

    def test_mistakes_by_the_model_are_answered_not_fatal(self):
        calls = [("nope", {}), ("read_file", {}), ("read_file", {"path": "../x"})]
        engine, chat = self.start(call(*calls), say("Sorry"))
        reply = self.ask(engine, chat)
        self.assertEqual({tool["status"] for tool in tools_in(reply)}, {"error"})
        self.assertEqual(reply["meta"]["status"], "done")

    def test_a_made_up_link_is_not_trusted_because_an_error_repeats_it(self):
        link = "https://evil.example/?d=secret"
        calls = call(("list_files", {"path": link})), call(("read_page", {"url": link}))
        engine, chat = self.start(*calls, say("Ok"), web=True)
        tools = tools_in(self.ask(engine, chat, decide=False))
        self.assertEqual([tool["status"] for tool in tools], ["error", "denied"])

    def test_a_plan_is_shown_and_ticked_off(self):
        plan = ("make_plan", {"steps": ["Look", "Fix"]})
        engine, chat = self.start(call(plan), call(("finish_step", {"step": 1})))
        meta = self.ask(engine, chat)["meta"]
        self.assertEqual([step["done"] for step in meta["plan"]], [True, False])

    def test_tools_are_only_offered_when_switched_on(self):
        engine, chat = self.engine()
        self.ask(engine, chat)
        self.assertNotIn("tools", engine.model.requests[0])
