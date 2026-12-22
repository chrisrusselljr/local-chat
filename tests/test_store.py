import sqlite3
import time

from localchat.store import KEEP_DELETED, SCHEMA, NotFound, Store, plain_text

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

    def test_a_deleted_chat_can_come_back_for_30_days(self):
        self.store.delete_chat(self.chat)
        self.assertRaises(NotFound, self.store.chat, self.chat)
        self.store.restore_chat(self.chat)
        self.assertEqual(len(self.store.chats()), 1)
        self.store.delete_chat(self.chat)
        self.store.purge()
        self.assertEqual([c["id"] for c in self.store.shelf()], [self.chat])
        self.store.update_chat(self.chat, deleted=time.time() - KEEP_DELETED - 1)
        self.store.purge()
        self.store.restore_chat(self.chat)
        self.assertEqual(self.store.chats() + self.store.shelf(), [])

    def test_images_in_messages_are_kept(self):
        self.store.add_message(self.chat, "user", [{"type": "image", "id": "a.png"}])
        self.assertEqual(self.store.purge(), {"a.png"})

    def test_images_in_the_queue_are_kept(self):
        image = {"type": "image", "id": "a.png"}
        self.store.update_chat(self.chat, queue=[{"id": "q", "parts": [image]}])
        self.assertEqual(self.store.purge(), {"a.png"})

    def test_only_a_deleted_chat_can_be_erased(self):
        self.add("Hi")
        self.store.erase_chat(self.chat)
        self.assertEqual(len(self.store.messages(self.chat)), 1)
        self.store.delete_chat(self.chat)
        self.store.erase_chat(self.chat)
        self.assertEqual(self.store.shelf() + self.store.messages(self.chat), [])

    def test_an_archived_chat_is_found_by_search_(self):
        self.add("The heron")
        self.store.archive_chat(self.chat)
        self.assertEqual(self.store.chats(), [])
        self.assertEqual([c["id"] for c in self.store.shelf()], [self.chat])
        self.assertTrue(self.store.chats("heron")[0]["archived"])
        self.add("An answer from the queue")
        self.assertEqual(self.store.chats(), [])
        self.store.archive_chat(self.chat, False)
        self.assertEqual([c["id"] for c in self.store.chats()], [self.chat])
        self.assertEqual(self.store.shelf(), [])

    def test_chats_from_the_first_version_still_open(self):
        path = self.home / "old.sqlite"
        old = sqlite3.connect(path)
        old.executescript(SCHEMA)
        old.execute(
            "INSERT INTO chats (id, title, created, updated) VALUES ('a', 'Old', 1, 1)"
        )
        old.commit()
        old.close()
        for _ in range(2):
            store = Store(path)
            self.assertEqual([c["title"] for c in store.chats()], ["Old"])
            store.archive_chat("a", False)
            store.close()

    def test_editing_an_early_message_forgets_a_summary_that_covers_it(self):
        first, second = self.add("One"), self.add("Two")
        self.store.update_chat(self.chat, summary="S", summary_through=first)
        self.store.truncate(self.chat, second)
        self.assertEqual(self.store.chat(self.chat)["summary"], "S")
        self.store.truncate(self.chat, first)
        self.assertEqual(self.store.chat(self.chat)["summary"], "")

    def test_a_summary_that_was_told_of_a_replaced_answer_is_forgotten(self):
        first, last = self.add("One"), self.add("Two")
        self.store.update_chat(
            self.chat, summary="S", summary_through=first, summary_saw=last
        )
        self.store.truncate(self.chat, last)
        self.assertEqual(self.store.chat(self.chat)["summary"], "")

    def test_replies_cut_off_by_a_crash_are_closed(self):
        tool = {"type": "tool", "id": "a", "name": "x", "status": "waiting"}
        self.store.add_message(self.chat, "assistant", [tool], {"status": "running"})
        self.store.mark_interrupted()
        message = self.store.messages(self.chat)[0]
        self.assertEqual(message["meta"]["status"], "stopped")
        self.assertEqual(message["parts"][0]["status"], "stopped")
