import json
from unittest.mock import patch

from localchat.history import CUT_SHORT, OMITTED, History, TooLong, to_model
from localchat.model import Cancel

from .support import TestCase, say


def words(count: int) -> str:
    return "word " * count


class CompactionTest(TestCase):
    def history(self, context: int):
        engine, self.chat = self.engine()
        engine.model.context = context
        self.store, self.model = engine.store, engine.model
        return History(self.store, self.model, self.chat, [], "low")

    def add(self, role: str, *parts) -> None:
        parts = [
            p if isinstance(p, dict) else {"type": "text", "text": p} for p in parts
        ]
        self.store.add_message(self.chat, role, list(parts))

    def talk(self, count: int, label: str = "Question") -> None:
        for n in range(count):
            self.add("user", f"{label} {n} {words(500)}")
            self.add("assistant", f"Answer {n} {words(500)}")

    def build(self, history) -> dict:
        self.said = []
        reply = {"id": 10**9, "role": "assistant", "parts": []}
        reply["meta"] = {"status": "running"}
        messages = self.store.messages(self.chat) + [reply]
        return history.request(messages, Cancel(), self.said.append)

    def test_a_short_chat_is_sent_whole(self):
        history = self.history(65536)
        self.add("user", "Hello")
        self.assertEqual(self.build(history)["messages"][-1]["content"], "Hello")
        self.assertEqual(self.said, [])

    def test_old_tool_output_goes_first_and_stays_gone(self):
        history = self.history(16000)
        self.add("user", "Read them")
        tools = [
            {
                "type": "tool",
                "id": str(n),
                "name": "read_file",
                "args": "{}",
                "step": True,
            }
            | {"title": "Read", "status": "done", "result": words(1200)}
            for n in range(8)
        ]
        self.add("assistant", *tools)
        self.add("user", "And?")
        request = self.build(history)
        results = [m["content"] for m in request["messages"] if m["role"] == "tool"]
        self.assertEqual(results[0], OMITTED)
        self.assertNotIn(OMITTED, results[-3:])
        self.assertEqual(self.model.summaries, [])
        self.assertEqual(self.build(history), request)  # Same start, so it is cached.

    def test_long_chats_are_summarised_and_the_newest_kept(self):
        history = self.history(12000)
        self.talk(7)
        before = history._request(self.store.messages(self.chat))["messages"]
        self.add("user", f"Latest question {words(2000)}")
        messages = self.build(history)["messages"]
        self.assertIn("Summary 1", messages[0]["content"])
        self.assertIn("Latest question", messages[-1]["content"])
        self.assertLess(self.model.count_tokens({"messages": messages}), history.budget)
        # Asked for right after the conversation the model has already read.
        asked = json.loads(self.model.summaries[0])["messages"]
        self.assertEqual(asked[:-1], before)

    def test_a_second_summary_still_knows_the_first(self):
        history = self.history(12000)
        self.talk(9)
        self.build(history)
        first = len(self.model.summaries)
        self.talk(8, "More")
        self.build(history)
        self.assertIn(f"Summary {first}", self.model.summaries[first])

    def test_a_chat_too_long_to_read_at_once_is_summarised_in_pieces(self):
        history = self.history(8000)
        self.talk(20)
        self.build(history)
        self.assertGreater(len(self.model.summaries), 1)
        self.assertIn("Question 0", self.model.summaries[0])

    def test_room_is_made_between_messages_before_it_runs_out(self):
        history = self.history(12000)
        self.talk(2)
        history.tidy(self.store.messages(self.chat), Cancel())
        self.assertEqual((self.model.summaries, self.model.warmed_up), ([], 0))
        self.talk(4)
        history.tidy(self.store.messages(self.chat), Cancel())
        self.assertEqual((len(self.model.summaries), self.model.warmed_up), (1, 1))
        last = self.store.messages(self.chat)[-1]["id"]
        self.assertEqual(self.store.chat(self.chat)["summary_saw"], last)
        self.add("user", "Next")
        self.build(history)
        self.assertEqual(self.said, [])

    def test_the_last_exchange_always_stays_word_for_word(self):
        history = self.history(12000)
        self.talk(2)
        self.add("user", "Write it")
        self.add("assistant", f"The long draft {words(5000)}")
        history.tidy(self.store.messages(self.chat), Cancel())
        self.assertEqual(len(self.model.summaries), 1)
        self.add("user", "Shorten it")
        self.assertIn("The long draft", json.dumps(self.build(history)))

    def test_with_a_folder_it_is_reminded_to_plan_after_a_first_look(self):
        def look(name):
            return {
                "type": "tool",
                "id": name,
                "name": name,
                "args": "{}",
                "step": True,
            }

        history = self.history(12000)
        self.add("user", "Do three things")
        self.add("assistant", look("list_files"), look("read_file"))
        self.assertNotIn("Automatic note", json.dumps(self.build(history)))
        self.store.update_chat(self.chat, options={"folder": str(self.folder)})
        messages = self.build(history)["messages"]
        noted = ["Automatic note" in message["content"] for message in messages]
        self.assertEqual(noted, [False, False, False, True, False, False])

    def test_a_side_question_does_not_follow_another_question(self):
        history = self.history(16000)
        self.add("user", "Hello")
        history.aside(self.store.messages(self.chat), "Summary?", 100, Cancel())
        asked = self.model.asides[-1]["messages"]
        self.assertEqual([m["role"] for m in asked], ["system", "user"])
        self.assertIn("Hello", asked[-1]["content"])

    def test_one_message_that_cannot_fit_is_explained(self):
        history = self.history(4000)
        self.add("user", words(20000))
        self.assertRaisesRegex(TooLong, "too long for the model", self.build, history)


class ReplayTest(TestCase):
    def test_a_reply_with_tools_becomes_alternating_steps(self):
        tool = {"type": "tool", "name": "t", "args": "{}", "result": "r"}
        parts = [
            {"type": "text", "text": "Looking"},
            {**tool, "id": "1", "step": True},
            {**tool, "id": "2", "step": False},
            {**tool, "id": "3", "step": True},
            {"type": "text", "text": "Found it"},
        ]
        roles = [
            m["role"] for m in to_model([{"role": "assistant", "parts": parts}], True)
        ]
        expected = ["assistant", "tool", "tool", "assistant", "tool", "assistant"]
        self.assertEqual(roles, expected)

    def test_a_call_cut_off_half_way_does_not_poison_the_chat(self):
        tool = {
            "type": "tool",
            "id": "1",
            "name": "t",
            "args": '{"path": "a',
            "step": True,
        }
        steps = to_model([{"role": "assistant", "parts": [tool]}], True)
        self.assertEqual(steps[0]["tool_calls"][0]["function"]["arguments"], "{}")

    def test_messages_in_a_row_become_one_with_their_images(self):
        def you(*parts):
            return {"role": "user", "parts": list(parts)}

        picture = {"type": "image", "id": "x.png"}
        cut = {"role": "assistant", "parts": [], "meta": {"cut": True}}
        messages = [you(picture), cut, you({"type": "text", "text": "And this"})]
        with patch("localchat.history._data_url", return_value="data:"):
            (message,) = to_model(messages, vision=True)
        self.assertEqual(
            [piece.get("text", "image") for piece in message["content"]],
            ["image", "Describe this image.", "And this", CUT_SHORT],
        )

    def test_a_reply_stopped_before_its_first_word_leaves_nothing_behind(self):
        def message(role, *texts, **meta):
            parts = [{"type": "text", "text": text} for text in texts]
            return {"role": role, "parts": parts, "meta": meta}

        chat = [
            message("user", "Write it"),
            message("assistant", "The start", status="done", carried_on=True),
            message("assistant", status="stopped", continues=1),
        ]
        sent = to_model([*chat, message("user", "Never mind")], vision=True)
        self.assertEqual(
            [m["content"] for m in sent], ["Write it", "The start", "Never mind"]
        )
        stopped = message("assistant", status="stopped")
        (only,) = to_model([chat[0], stopped, message("user", "B")], vision=True)
        self.assertEqual(only["content"], "Write it\n\nB")

    def test_a_model_without_vision_is_told_about_images(self):
        parts = [{"type": "image", "id": "x"}, {"type": "text", "text": "What is it?"}]
        (message,) = to_model([{"role": "user", "parts": parts}], vision=False)
        self.assertIn("cannot see it", message["content"])
