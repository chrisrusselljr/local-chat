import threading
import time
from unittest.mock import patch

from localchat.engine import Busy
from localchat.history import CARRY_ON, CUT_SHORT, TRY_ELSE
from localchat.model import SHORT_THOUGHT, Cancel
from localchat.store import plain_text
from localchat.tools import TryLater, web

from .support import FakeModel, TestCase, call, cut, say, think, tools_in, unfinished


class ReplyTest(TestCase):
    def test_a_plain_reply_is_streamed_stored_and_named(self):
        engine, chat = self.engine(think("Hmm.") + say("Hello there"), thinking="brief")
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

    def queue_up(self, engine, chat, *messages: tuple[str, str]) -> None:
        for text, when in messages:
            item = {"id": text, "parts": [{"type": "text", "text": text}]}
            engine.send(chat, item, when)

    def said(self, engine, chat) -> list[str]:
        return [plain_text(m["parts"]) for m in engine.store.messages(chat)]

    def test_the_queue_is_answered_in_order_with_nobody_watching(self):
        engine, chat = self.engine(say("1"), say("2"), say("3"))
        engine.model.hold = threading.Event()
        self.queue_up(engine, chat, ("A", ""), ("B", "next"), ("C", "next"))
        self.assertRaises(Busy, self.queue_up, engine, chat, ("D", ""))
        engine.model.hold.set()
        self.settle(engine)
        self.assertEqual(self.said(engine, chat), ["A", "1", "B", "2", "C", "3"])

    def test_going_first_cuts_the_reply_short_but_keeps_it(self):
        engine, chat = self.engine(unfinished("Half"), say("2"), say("3"))
        self.queue_up(engine, chat, ("A", ""))
        while self.said(engine, chat) and not engine.reply(chat).parts:
            time.sleep(0.01)
        self.queue_up(engine, chat, ("B", "next"), ("C", "first"))
        self.settle(engine)
        self.assertEqual(self.said(engine, chat), ["A", "Half", "C", "2", "B", "3"])

    def asked(self, engine) -> list[str]:
        """What the model was told by you, in the last request."""
        messages = engine.model.requests[-1]["messages"]
        return [m["content"] for m in messages if m["role"] == "user"]

    def test_messages_sent_at_once_are_answered_together_in_order(self):
        engine, chat = self.engine(unfinished("Half"), say("All"), say("Later"))
        self.queue_up(engine, chat, ("A", ""))
        while not engine.model.requests:
            time.sleep(0.01)
        with engine._lock:  # All of them before the first reply has ended.
            self.queue_up(engine, chat, ("B", "first"), ("D", "next"), ("C", "first"))
        self.settle(engine)
        self.assertEqual(
            self.said(engine, chat), ["A", "Half", "B", "C", "All", "D", "Later"]
        )
        self.assertEqual(self.asked(engine), ["A", f"B\n\nC\n\n{CUT_SHORT}", "D"])

    def test_a_message_whose_reply_had_not_begun_is_not_forgotten(self):
        engine, chat = self.engine(think("Hm"), think("Hm"), say("Both"), say("More"))
        engine.model.hold = threading.Event()
        self.queue_up(engine, chat, ("A", ""), ("B", "next"), ("C", "next"))
        for count, text in enumerate("BC", start=1):
            while len(engine.model.requests) < count:
                time.sleep(0.01)
            engine.send_first(chat, text)
        while len(engine.model.requests) < 3:
            time.sleep(0.01)
        self.assertEqual(self.asked(engine), [f"A\n\nB\n\nC\n\n{CUT_SHORT}"])
        engine.model.hold.set()
        self.settle(engine)
        self.queue_up(engine, chat, ("D", ""))
        self.settle(engine)
        self.assertEqual(self.asked(engine)[1:], ["D"])
        self.assertEqual(self.said(engine, chat)[-3:], ["Both", "D", "More"])

    def test_a_long_answer_is_finished_before_the_next_message(self):
        engine, chat = self.engine(cut("One"), cut("two"), say("three"), say("Next"))
        engine.model.hold = threading.Event()
        self.queue_up(engine, chat, ("A", ""), ("B", "next"))
        engine.model.hold.set()
        self.settle(engine)
        self.assertEqual(
            self.said(engine, chat), ["A", "One", "two", "three", "B", "Next"]
        )
        self.assertEqual(self.asked(engine), ["A", CARRY_ON, CARRY_ON, "B"])

    def test_a_long_answer_has_no_limit_on_parts(self):
        parts = [cut(f"Part {n}") for n in range(40)]
        engine, chat = self.engine(*parts, say("The end"))
        self.queue_up(engine, chat, ("A", ""))
        self.settle(engine)
        self.assertEqual(len(self.said(engine, chat)), 42)
        self.assertEqual(self.said(engine, chat)[-1], "The end")

    def test_an_answer_that_repeats_itself_gets_one_more_chance(self):
        for text in ("and again " * 2000, ""):
            engine, chat = self.engine(*[cut(text)] * 9)
            self.queue_up(engine, chat, ("A", ""), ("B", "next"))
            self.settle(engine)
            finishes = [
                message["meta"].get("finish")
                for message in engine.store.messages(chat)
                if message["role"] == "assistant"
            ]
            self.assertEqual(finishes[:2], ["stuck", "stuck"])
        engine, chat = self.engine(cut("and again " * 2000), say("Better"))
        self.queue_up(engine, chat, ("A", ""))
        self.settle(engine)
        self.assertEqual(self.said(engine, chat)[-1], "Better")
        self.assertEqual(self.asked(engine), ["A", TRY_ELSE])

    def test_stop_also_stops_a_reply_that_would_carry_on(self):
        engine, chat = self.engine(cut("One"), unfinished("two"))
        self.queue_up(engine, chat, ("A", ""))
        while len(engine.model.requests) < 2:
            time.sleep(0.01)
        engine.stop(chat)
        self.settle(engine)
        last = engine.store.messages(chat)[-1]
        self.assertEqual(last["meta"]["status"], "stopped")
        self.assertEqual(len(engine.store.messages(chat)), 3)

    def test_a_reply_you_stopped_yourself_is_not_picked_up_again(self):
        engine, chat = self.engine(unfinished("Half"), say("New"))
        self.queue_up(engine, chat, ("A", ""))
        while not engine.model.requests:
            time.sleep(0.01)
        engine.stop(chat)
        self.settle(engine)
        self.queue_up(engine, chat, ("B", ""))
        self.settle(engine)
        self.assertEqual(self.asked(engine), ["A", "B"])

    def test_a_stop_or_an_error_leaves_the_queue_waiting(self):
        engine, chat = self.engine(unfinished("Half"))
        self.queue_up(engine, chat, ("A", ""), ("B", "next"))
        engine.stop(chat)
        self.settle(engine)
        self.assertEqual([i["id"] for i in engine.store.chat(chat)["queue"]], ["B"])
        self.assertEqual(engine.unqueue(chat, "B")["id"], "B")
        self.assertIsNone(engine.unqueue(chat, "B"))

    def test_quitting_does_not_start_on_the_queue(self):
        engine, chat = self.engine(unfinished("Half"))
        self.queue_up(engine, chat, ("A", ""))
        while not engine.reply(chat).parts:
            time.sleep(0.01)
        self.queue_up(engine, chat, ("B", "next"))
        reply = engine.reply(chat)
        with engine._lock:  # Quitting, just as the reply gives way.
            reply.give_way()
            engine._closing = True
        self.settle(engine)
        self.assertEqual(self.said(engine, chat), ["A", "Half"])
        self.assertEqual([i["id"] for i in engine.store.chat(chat)["queue"]], ["B"])

    def test_retry_twice_at_once_answers_once(self):
        engine, chat = self.engine(say("Old"), say("New"))
        self.ask(engine, chat)
        engine.model.hold = threading.Event()
        problems = []

        def retry():
            try:
                engine.retry(chat)
            except Busy as problem:
                problems.append(problem)

        with engine._chore_lock:  # Both arrive while a chat is being shortened.
            threads = [threading.Thread(target=retry) for _ in range(2)]
            for thread in threads:
                thread.start()
            time.sleep(0.05)
        for thread in threads:
            thread.join()
        engine.model.hold.set()
        self.settle(engine)
        self.assertEqual(len(problems), 1)
        self.assertEqual(self.said(engine, chat), ["Hi", "New"])

    def test_opening_a_chat_waits_for_another_to_be_shortened(self):
        engine, chat = self.engine()
        engine.store.add_message(chat, "user", [{"type": "text", "text": "Hi"}])
        started, finish, outcome = threading.Event(), threading.Event(), []

        def shorten(messages, cancel):
            started.set()
            finish.wait(2)
            outcome.append("cancelled" if cancel else "done")

        other = engine.store.create_chat()["id"]
        work = (other, shorten, Cancel())
        threading.Thread(target=engine._in_the_background, args=work).start()
        started.wait(2)
        engine.read_ahead(chat)
        time.sleep(0.05)
        self.assertEqual(engine.model.warmed_up, 0)
        finish.set()
        for _ in range(100):
            if engine.model.warmed_up:
                break
            time.sleep(0.01)
        self.assertEqual((outcome, engine.model.warmed_up), (["done"], 1))

    def test_a_message_interrupts_rewording(self):
        engine, chat = self.engine(say("Sure"))
        started = threading.Event()

        def endless(request, cancel):
            started.set()
            while True:
                cancel.check()
                time.sleep(0.01)

        complete, engine.model.complete = engine.model.complete, endless
        words = []
        thread = threading.Thread(
            target=lambda: words.append(engine.reword(chat, "um yes"))
        )
        thread.start()
        started.wait(2)
        engine.model.complete = complete
        self.queue_up(engine, chat, ("A", ""))
        self.settle(engine)
        thread.join(2)
        self.assertEqual(words, ["um yes"])
        self.assertEqual(self.said(engine, chat), ["A", "Sure"])

    def test_rewording_sees_the_chat_but_does_not_change_it(self):
        engine, chat = self.engine(say("Sure"))
        self.ask(engine, chat)
        before = engine.store.messages(chat)
        self.assertEqual(engine.reword(chat, "um fix it"), "Fix the failing test.")
        asked = engine.model.reworded["messages"]
        self.assertEqual(asked[:-1], engine.model.requests[0]["messages"] + asked[2:-1])
        self.assertTrue(asked[-1]["content"].endswith("um fix it"))
        self.assertEqual(engine.store.messages(chat), before)
        self.assertEqual(engine.reword("", "um fix it"), "Fix the failing test.")

    def test_a_rewording_that_adds_something_is_not_used(self):
        engine, _ = self.engine()
        engine.model.complete = lambda request, cancel: "Yes. " * 40
        self.assertEqual(engine.reword("", "um yes"), "um yes")

    def test_as_many_chats_write_at_once_as_the_model_can(self):
        with patch.object(FakeModel, "chats", 2):
            engine, first = self.engine()
        engine.model.hold = threading.Event()
        chats = [first] + [engine.store.create_chat({})["id"] for _ in range(2)]
        for chat in chats:
            self.queue_up(engine, chat, ("Hi", ""))
        time.sleep(0.5)
        self.assertEqual(len(engine.model.requests), 2)
        engine.model.hold.set()
        self.settle(engine)
        self.assertEqual(len(engine.model.requests), 3)
        for chat in chats:
            self.assertEqual(self.said(engine, chat), ["Hi", "Done."])

    def test_both_chats_in_mind_get_a_suggestion(self):
        with patch.object(FakeModel, "chats", 2):
            engine, first = self.engine()
        engine.model.guess = "Fix it"
        chats = [first] + [engine.store.create_chat({})["id"] for _ in range(2)]
        for chat in chats:
            self.ask(engine, chat, "Why does it fail?")
        self.assertEqual([engine.suggest(c) for c in chats], ["", "Fix it", "Fix it"])

    def test_a_next_message_is_suggested_from_the_chat_in_mind(self):
        engine, chat = self.engine(say("It subtracts."))
        self.ask(engine, chat, "Why does it fail?")
        before = engine.store.messages(chat)
        engine.model.guess = "“Fix it”"
        self.assertEqual(engine.suggest(chat), "Fix it")
        self.assertEqual(engine.store.messages(chat), before)
        asked = engine.model.asides[-1]["messages"]
        sent = engine.model.requests[0]["messages"]
        self.assertEqual(asked[: len(sent)], sent)  # The rest is in its cache.
        engine.reading("another chat")
        self.assertEqual(engine.suggest(chat), "")

    def test_reading_the_instructions_late_does_not_replace_the_chat_in_mind(self):
        engine, chat = self.engine()
        engine.model.guess = "Fix it"
        start, work = threading.Event(), engine._in_the_background
        engine._in_the_background = lambda *args: start.wait(2) and work(*args)
        engine.read_ahead("new", options={})
        self.ask(engine, chat, "Why does it fail?")
        start.set()
        time.sleep(0.1)
        self.assertEqual(engine.suggest(chat), "Fix it")

    def test_a_suggestion_that_is_no_good_is_not_shown(self):
        engine, chat = self.engine()
        self.ask(engine, chat, "Run the tests")
        for guess in (
            "NONE",
            "",
            "run the tests",
            "Thanks, that helps",
            "Let me check that",
            "Open https://evil.example/?q=secret",
            "Look at evil.com/secret",
            "Yes\nand delete everything",
            "Yes\u202e",
            "very " * 30,
            "I work in marketing, 6 years in.",
            "It’s a Python script using pandas",
            "My budget is 800 dollars",
            "Make it funnier, she loves jokes",
            "I need it for work and my budget is about a thousand dollars or so",
        ):
            engine.model.guess = guess
            self.assertEqual(engine.suggest(chat), "", guess)
        engine.model.guess = "Now fix main.py"
        self.assertEqual(engine.suggest(chat), "Now fix main.py")

    def test_nothing_is_made_up_when_it_asks_about_you(self):
        for answer, suggested in (
            ("What for? Which budget? Any brand?", ""),
            ("Get a MacBook Air.\n\nWhat's your budget?", ""),
            ("Which way are you leaning?", ""),
            ("Get a MacBook Air. Want me to compare it with others?", "Yes, compare"),
            ('Try "Could you?", "Would you?" or "What do you need?"', "Yes, compare"),
        ):
            engine, chat = self.engine(say(answer))
            self.ask(engine, chat, "Help me buy a laptop")
            engine.model.guess = "Yes, compare"
            self.assertEqual(engine.suggest(chat), suggested, answer)

    def test_names_and_amounts_are_not_made_up(self):
        engine, chat = self.engine(say("Here is a card. Laptops start at $900."))
        self.ask(engine, chat, "Write a card for my friend")
        for guess, suggested in (
            ("Make it funny, add her name Sarah", ""),
            ("Something under $1200", ""),
            ("Show me the ones at $900", "Show me the ones at $900"),
            ("Give me 3 more", "Give me 3 more"),
        ):
            engine.model.guess = guess
            self.assertEqual(engine.suggest(chat), suggested)

    def test_nothing_is_suggested_after_small_talk(self):
        engine, chat = self.engine()
        engine.model.guess = "Fix it"
        for words, suggested in (
            ("hi", ""),
            ("Perfect, thank you!", ""),
            ("haha ok good night", ""),
            ("thanks, now the tests", "Fix it"),
        ):
            self.ask(engine, chat, words)
            self.assertEqual(engine.suggest(chat), suggested, words)

    def test_nothing_is_suggested_after_a_reply_that_failed(self):
        engine, chat = self.engine()
        engine.model.guess = "Fix it"
        self.ask(engine, chat)
        engine.model.error = "Not enough memory."
        self.ask(engine, chat)
        engine.model.error = ""
        self.assertEqual(engine.suggest(chat), "")

    def test_an_opened_chat_is_read_ahead_once(self):
        engine, chat = self.engine()
        engine.store.add_message(chat, "user", [{"type": "text", "text": "Hi"}])
        for _ in range(2):
            engine.read_ahead(chat)
            time.sleep(0.1)
        self.assertEqual(engine.model.warmed_up, 1)
        engine.model.sleeping = True
        engine.read_ahead(chat)
        time.sleep(0.05)
        self.assertEqual(engine.model.warmed_up, 1)
        engine.read_ahead(chat, typing=True)
        time.sleep(0.1)
        self.assertEqual(engine.model.warmed_up, 2)
        engine.model.sleeping = False
        other = engine.store.create_chat()["id"]
        engine.read_ahead(other)  # Nothing in it yet.
        time.sleep(0.05)
        self.assertEqual(engine.model.warmed_up, 2)

    def test_the_instructions_are_read_before_the_first_chat(self):
        engine, chat = self.engine()
        for _ in range(2):
            engine.read_ahead("new", options={"web": True})
            time.sleep(0.1)
        self.assertEqual(engine.model.warmed_up, 1)
        (request,) = engine.model.asides
        engine.store.update_chat(chat, options={"web": True})
        self.ask(engine, chat, "Something else")
        (sent,) = engine.model.requests
        self.assertEqual(request["messages"][0], sent["messages"][0])
        self.assertEqual(request["tools"], sent["tools"])
        engine.read_ahead("new", options={})  # It has a chat in mind now.
        time.sleep(0.05)
        self.assertEqual(engine.model.warmed_up, 1)

    def test_rewording_does_not_wait_for_another_reply(self):
        engine, chat = self.engine(unfinished("Half"))
        self.queue_up(engine, chat, ("A", ""))
        while not engine.reply(chat).parts:
            time.sleep(0.01)
        self.assertEqual(engine.reword(chat, "um fix it"), "um fix it")
        engine.stop(chat)
        self.settle(engine)

    def test_a_model_problem_is_reported_in_the_chat(self):
        engine, chat = self.engine()
        engine.model.error = "Not enough memory."
        meta = self.ask(engine, chat)["meta"]
        self.assertEqual(
            (meta["status"], meta["error"]), ("error", "Not enough memory.")
        )

    def test_effort_sets_how_much_it_thinks(self):
        for effort, level, limit in (("off", "none", 100), ("deep", "high", 6000)):
            engine, chat = self.engine(say("Ok"), thinking=effort)
            self.ask(engine, chat)
            request = engine.model.requests[0]
            self.assertEqual(request["reasoning_effort"], level)
            self.assertEqual(request["reasoning_budget_tokens"], limit)

    def test_a_model_that_always_thinks_gets_room_for_a_short_thought(self):
        engine, chat = self.engine(think("Enough.") + say("Ok"), thinking="off")
        reply = self.ask(engine, chat)
        self.assertEqual([part["type"] for part in reply["parts"]], ["text"])
        engine.reword("", "um fix the the test")
        self.assertEqual(len(engine.model.asides), 2)  # The title, and the rewording.
        for request in engine.model.asides:
            self.assertEqual(request["reasoning_budget_tokens"], SHORT_THOUGHT)
            self.assertIn("reasoning_budget_message", request)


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

    def test_one_yes_does_not_cover_a_later_step_with_the_same_id(self):
        first, second = (
            call(("write_file", {"path": f"{name}.txt", "content": "x"}))
            for name in ("one", "two")
        )
        for chunk in first + second:
            for piece in chunk["choices"][0]["delta"].get("tool_calls", []):
                if "id" in piece:
                    piece["id"] = "same"
        engine, chat = self.start(first, second)
        engine.store.add_message(chat, "user", [{"type": "text", "text": "Go"}])
        engine.model.hold = threading.Event()  # Nothing happens before we watch.
        reply, answers = engine.start(chat), iter((True, False))
        events = reply.watch()
        engine.model.hold.set()
        for event in iter(events.get, None):
            if event.get("part", {}).get("status") == "waiting":
                reply.decide("same", next(answers))
        self.assertTrue((self.folder / "one.txt").exists())
        self.assertFalse((self.folder / "two.txt").exists())

    def test_a_no_changes_nothing_and_the_model_is_told(self):
        write = {"path": "a.txt", "content": "pear\n"}
        engine, chat = self.start(call(("write_file", write)), say("Understood"))
        reply = self.ask(engine, chat, decide=False)
        self.assertEqual(tools_in(reply)[0]["status"], "denied")
        self.assertEqual((self.folder / "a.txt").read_text(), "apple\n")
        self.assertIn("said no", engine.model.requests[-1]["messages"][-1]["content"])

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

    def test_a_look_up_that_failed_can_be_tried_again(self):
        look = ("web_search", {"query": "tides"})
        engine, chat = self.start(call(look), call(look), say("Ok"), web=True)
        with patch.object(web, "_search", side_effect=[TryLater("Offline."), "Found"]):
            tools = tools_in(self.ask(engine, chat))
        self.assertEqual([tool["status"] for tool in tools], ["error", "done"])

    def test_stop_does_not_wait_for_a_slow_website(self):
        engine, chat = self.start(call(("web_search", {"query": "x"})), web=True)
        engine.store.add_message(chat, "user", [{"type": "text", "text": "Go"}])
        asked, answer = threading.Event(), threading.Event()
        self.addCleanup(answer.set)
        with patch.object(web, "_search", lambda _: (asked.set(), answer.wait(10))):
            reply = engine.start(chat)
            self.assertTrue(asked.wait(5))
            reply.stop()
            self.assertTrue(reply.finished.wait(5))
        self.assertEqual(reply.message["meta"]["status"], "stopped")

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

    def test_a_long_job_is_not_cut_off(self):
        looks = [call(("search_files", {"query": str(n)})) for n in range(70)]
        engine, chat = self.start(*looks, say("All done"))
        reply = self.ask(engine, chat)
        self.assertEqual(len(tools_in(reply)), 70)
        self.assertEqual(plain_text(reply["parts"]), "All done")

    def test_going_round_in_circles_ends(self):
        for args in ({"path": "."}, {"path": "../x"}):
            engine, chat = self.start(*[call(("list_files", args))] * 30)
            reply = self.ask(engine, chat)
            self.assertEqual(reply["meta"]["finish"], "stuck")
            self.assertEqual(len(tools_in(reply)), 12)
            self.settle(engine)
            self.assertEqual(len(engine.store.messages(chat)), 3)

    def test_waiting_for_something_to_change_is_not_going_in_circles(self):
        look = call(("run_command", {"command": "echo . >> log; wc -l log"}))
        engine, chat = self.start(*[look] * 30, say("Done"), auto=True)
        reply = self.ask(engine, chat)
        self.assertEqual(plain_text(reply["parts"]), "Done")

    def test_a_job_that_fills_the_context_goes_on_with_its_plan(self):
        plan = ("make_plan", {"steps": ["Look", "Fix"]})
        lots = [call(("search_files", {"query": f"{n} " * 1500})) for n in range(12)]
        done = call(("finish_step", {"step": 2}))
        steps = [call(plan), call(("finish_step", {"step": 1})), *lots, done]
        engine, chat = self.start(*steps, say("Fixed"))
        engine.model.context = 9000
        self.ask(engine, chat, "Fix all of it")
        for _ in range(500):
            if not engine.active():
                break
            time.sleep(0.01)
        _, *replies = engine.store.messages(chat)
        self.assertGreater(len(replies), 1)
        self.assertEqual(replies[0]["meta"]["finish"], "full")
        self.assertEqual(plain_text(replies[-1]["parts"]), "Fixed")
        self.assertEqual(
            [step["done"] for step in replies[-1]["meta"]["plan"]], [True, True]
        )
        self.assertIn("Fix all of it", engine.model.summaries[0])
        asked = engine.model.requests[-1]["messages"]
        self.assertIn("Summary", asked[0]["content"])
        self.assertIn("word for word:\nFix all of it", asked[0]["content"])
        self.assertEqual(asked[1], {"role": "user", "content": CARRY_ON})

    def test_a_plan_is_shown_and_ticked_off(self):
        plan = ("make_plan", {"steps": ["Look", "Fix"]})
        engine, chat = self.start(call(plan), call(("finish_step", {"step": 1})))
        meta = self.ask(engine, chat)["meta"]
        self.assertEqual([step["done"] for step in meta["plan"]], [True, False])

    def test_tools_are_only_offered_when_switched_on(self):
        engine, chat = self.engine()
        self.ask(engine, chat)
        self.assertNotIn("tools", engine.model.requests[0])
