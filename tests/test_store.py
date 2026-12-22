from localchat.store import NotFound, Store, plain_text

from .support import TestCase


class StoreTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store(self.home / "chats.sqlite")
        self.addCleanup(self.store.close)
        self.chat = self.store.create_chat({"web": True})["id"]

    def add(self, text: str, role: str = "user") -> int:
        parts = [{"type": "text", "text": text}]
        return self.store.add_message(self.chat, role, parts)["id"]

    def test_chats_survive_a_restart(self):
        self.add("Hello")
        again = Store(self.home / "chats.sqlite")
        self.addCleanup(again.close)
        self.assertEqual(again.chat(self.chat)["options"], {"web": True})
        self.assertEqual(plain_text(again.messages(self.chat)[0]["parts"]), "Hello")

    def test_the_file_is_private(self):
        mode = (self.home / "chats.sqlite").stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_search_finds_titles_and_text_literally(self):
        self.add("The discount is 100% off")
        other = self.store.create_chat()["id"]
        self.store.update_chat(other, title="Trip to Rome")
        self.assertEqual([c["id"] for c in self.store.chats("rome")], [other])
        found = self.store.chats("100%")
        self.assertEqual([c["id"] for c in found], [self.chat])
        self.assertIn("100% off", found[0]["snippet"])
        self.assertIn(
            found[0]["message"], [m["id"] for m in self.store.messages(found[0]["id"])]
        )
        self.assertEqual(self.store.chats("100_"), [])

    def test_a_deleted_chat_can_come_back_until_it_is_purged(self):
        self.store.delete_chat(self.chat)
        self.assertRaises(NotFound, self.store.chat, self.chat)
        self.store.restore_chat(self.chat)
        self.assertEqual(len(self.store.chats()), 1)
        self.store.delete_chat(self.chat)
        self.store.purge()
        self.store.restore_chat(self.chat)
        self.assertEqual(self.store.chats(), [])

    def test_editing_an_early_message_forgets_a_summary_that_covers_it(self):
        first, second = self.add("One"), self.add("Two")
        self.store.update_chat(self.chat, summary="S", summary_through=first)
        self.store.truncate(self.chat, second)
        self.assertEqual(self.store.chat(self.chat)["summary"], "S")
        self.store.truncate(self.chat, first)
        self.assertEqual(self.store.chat(self.chat)["summary"], "")

    def test_replies_cut_off_by_a_crash_are_closed(self):
        tool = {"type": "tool", "id": "a", "name": "x", "status": "waiting"}
        self.store.add_message(self.chat, "assistant", [tool], {"status": "running"})
        self.store.mark_interrupted()
        message = self.store.messages(self.chat)[0]
        self.assertEqual(message["meta"]["status"], "stopped")
        self.assertEqual(message["parts"][0]["status"], "stopped")
