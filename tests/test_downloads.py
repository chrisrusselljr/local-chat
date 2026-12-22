import contextlib
import json
import time
from unittest.mock import patch

from localchat import config, downloads, hardware, library
from localchat.downloads import DownloadError, Downloads, choices, usual

from .hub import Hub
from .support import TestCase

FILES = {
    "Test-4B-Q2_K.gguf": b"2" * 3000,
    "Test-4B-Q4_K_M.gguf": b"4" * 9000,
    "Test-4B-Q8_0.gguf": b"8" * 20000,
    "Test-4B-imatrix.gguf": b"i" * 10,
    "MTP/mtp-Test-4B-Q4_K_M.gguf": b"h" * 10,
    "mmproj-F32.gguf": b"F" * 400,
    "mmproj-BF16.gguf": b"B" * 200,
}


class ChoiceTest(TestCase):
    def test_links_people_paste(self):
        Hub(self, FILES)
        for link in (
            "owner/test-GGUF",
            " https://huggingface.co/owner/test-GGUF ",
            "huggingface.co/owner/test-GGUF/tree/main",
            "https://huggingface.co/owner/test-GGUF?library=llama.cpp",
        ):
            self.assertEqual(usual(choices(link)).repo, "owner/test-GGUF", link)
        page = "https://huggingface.co/owner/test-GGUF/blob/main/Test-4B-Q8_0.gguf"
        (only,) = choices(page)
        self.assertEqual(only.label, "Q8_0")

    def test_other_text_is_refused(self):
        for link in (
            "",
            "llama",
            "https://example.com/a/b",
            "a/../b",
            "../..",
            "a/b/c",
        ):
            self.assertRaises(DownloadError, choices, link)

    def test_helpers_are_left_out_and_the_usual_size_is_proposed(self):
        Hub(self, FILES)
        found = choices("owner/test-GGUF")
        self.assertEqual([c.label for c in found], ["Q2_K", "Q4_K_M", "Q8_0"])
        chosen = usual(found)
        self.assertEqual(chosen.label, "Q4_K_M")
        names = [file.path for file in chosen.files]
        self.assertEqual(names, ["Test-4B-Q4_K_M.gguf", "mmproj-BF16.gguf"])

    def test_every_part_of_a_split_model_is_included(self):
        first, second = (f"Q4/Big-Q4_K_M-0000{n}-of-00002.gguf" for n in (1, 2))
        Hub(self, {first: b"1" * 10, second: b"2" * 10})
        (choice,) = choices("owner/big")
        self.assertEqual([file.path for file in choice.files], [first, second])

    def test_problems_are_explained(self):
        Hub(self, {})
        self.assertRaisesRegex(DownloadError, "no GGUF", choices, "owner/empty")
        self.assertRaisesRegex(DownloadError, "does not exist", choices, "owner/gone")
        with patch.object(downloads, "HUB", "http://127.0.0.1:9"):
            self.assertRaisesRegex(DownloadError, "online", choices, "owner/test")

    def test_the_proposal_suits_the_mac(self):
        compact = "Inkling 2 Mini Uncensored, compact"
        for memory, chip, name in (
            (64, "Apple M1 Max", "Qwen4 35B Uncensored"),
            (32, "Apple M1 Max", "Inkling 2 Mini Uncensored"),
            (16, "Apple M1 Pro", compact),
            (16, "Apple M99", compact),  # Unknown, so no reason to warn.
            (16, "Apple M1", "Qwen3.5 4B"),
            (8, "Apple M2", "Qwen3.5 4B"),
        ):
            with self.on(memory, chip):
                (best,) = [m for m in downloads.suggestions() if m["best"]]
                self.assertEqual((best["name"], best["warning"]), (name, ""), chip)

    def test_people_are_warned_before_they_download(self):
        with self.on(16, "Apple M1"):
            _, qwen, _, compact = downloads.suggestions()
        self.assertEqual(qwen["warning"], "Needs a Mac with 64 GB of memory")
        self.assertRegex(
            compact["warning"], r"Slow on this Mac: about \d words a second"
        )

    @contextlib.contextmanager
    def on(self, memory: int, chip: str):
        """As if on another Mac."""
        with (
            patch.object(config, "MEMORY_GB", memory),
            patch.object(config, "PRETEND", memory),
            patch.object(hardware, "chip", return_value=chip),
        ):
            yield


class DownloadTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.hub = Hub(self, FILES)
        self.downloads = Downloads()
        self.addCleanup(self.downloads.pause)

    def fetch(self) -> dict:
        self.downloads.start(usual(choices("owner/test-GGUF")))
        self.downloads.wait()
        return self.downloads.status()

    def until(self, check) -> None:
        end = time.monotonic() + 5
        while not check():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.005)

    def test_a_model_arrives_with_its_vision_file_ready_to_use(self):
        status = self.fetch()
        self.assertEqual((status["state"], status["received"]), ("done", 9200))
        (model,) = library.installed()
        self.assertEqual((model.id, model.name), (status["id"], "Test 4B"))
        self.assertEqual(model.projector.name, "mmproj-BF16.gguf")
        self.assertFalse(config.DOWNLOAD.exists())
        self.assertEqual(list(config.MODELS.rglob("*.part")), [])

    def test_a_lost_connection_continues_where_it_stopped(self):
        self.hub.drop_after = 4000
        self.assertEqual(self.fetch()["state"], "done")
        self.assertIn("bytes=4000-", self.hub.ranges)

    def test_it_continues_after_a_quit(self):
        self.hub.delay = 0.05
        self.downloads.start(usual(choices("owner/test-GGUF")))
        self.until(lambda: self.downloads.status()["received"] > 2000)
        self.downloads.pause()
        self.assertEqual(library.installed(), [])
        self.hub.delay = 0
        again = Downloads()
        self.assertEqual(again.status()["state"], "paused")
        self.assertGreater(again.status()["received"], 2000)
        again.resume()
        again.wait()
        self.assertEqual(again.status()["state"], "done")
        self.assertTrue(self.hub.ranges[-1])

    def test_cancelling_leaves_nothing_behind(self):
        self.hub.delay = 0.05
        self.downloads.start(usual(choices("owner/test-GGUF")))
        self.until(lambda: self.downloads.status()["received"] > 2000)
        self.assertRaisesRegex(DownloadError, "Another", self.fetch)
        self.downloads.cancel()
        self.assertIsNone(self.downloads.status())
        self.assertEqual(list(config.MODELS.iterdir()), [])
        self.assertIsNone(Downloads().status())

    def test_cancelling_a_second_size_keeps_the_first(self):
        self.fetch()
        self.hub.delay = 0.05
        self.downloads.start(choices("owner/test-GGUF")[-1])
        self.until(lambda: self.downloads.status()["received"] > 2000)
        self.downloads.cancel()
        (model,) = library.installed()
        self.assertTrue(model.path.exists() and model.projector.exists())
        self.assertEqual(list(config.MODELS.rglob("*.part")), [])

    def test_cancelling_an_update_keeps_the_model_that_works(self):
        (model,) = self.fetch() and library.installed()
        for change in (
            lambda: model.path.write_bytes(b"older, another size"),
            lambda: model.projector.unlink(),
        ):
            change()
            self.hub.delay = 0.05
            self.downloads.start(usual(choices("owner/test-GGUF")))
            self.downloads.cancel()
            self.assertTrue(model.path.exists())
            self.assertEqual(list(config.MODELS.rglob("*.part")), [])
            self.hub.delay = 0
            self.assertEqual(self.fetch()["state"], "done")
            self.assertEqual(self.downloads.status()["received"], 9200)

    def test_a_model_that_cannot_fit_is_refused(self):
        with patch.object(hardware, "fits", return_value=False):
            self.assertRaisesRegex(DownloadError, "too much for this Mac", self.fetch)
        self.assertEqual(list(config.MODELS.iterdir()), [])
        found = choices("owner/test-GGUF")
        with patch.object(hardware, "fits", side_effect=lambda size: size < 9200):
            self.assertLess(usual(found).size, 9200)

    def test_only_one_copy_of_the_app_downloads(self):
        self.hub.delay = 0.05
        self.downloads.start(usual(choices("owner/test-GGUF")))
        terminal = Downloads()
        self.assertRaisesRegex(DownloadError, "Another copy", terminal.resume)
        self.hub.delay = 0
        self.downloads.wait()
        terminal.resume()
        terminal.wait()
        self.assertEqual(terminal.status()["state"], "done")

    def test_the_terminal_command_takes_a_name_from_its_list(self):
        with (
            patch("sys.argv", ["local-chat-model", "Qwen3.5", "4b"]),
            patch.object(downloads, "choices", side_effect=choices) as asked,
            patch("builtins.print"),
        ):
            downloads.main()
        asked.assert_called_once_with(downloads.SMALL.link)
        self.assertEqual(len(library.installed()), 1)

    def test_a_damaged_file_is_never_used(self):
        self.hub.wrong_checksum = True
        status = self.fetch()
        self.assertEqual(status["state"], "failed")
        self.assertIn("damaged", status["detail"])
        self.assertEqual([p for p in config.MODELS.rglob("*") if p.is_file()], [])

    def test_a_full_disk_is_noticed_first(self):
        with patch.object(downloads, "SPARE_DISK", 1e18):
            self.assertRaisesRegex(DownloadError, "free space", self.fetch)
        self.assertIsNone(self.downloads.status())
        self.hub.delay = 0.05
        self.downloads.start(usual(choices("owner/test-GGUF")))
        self.until(lambda: self.downloads.status()["received"] > 2000)
        self.downloads.pause()
        with patch.object(downloads, "SPARE_DISK", 1e18):
            self.assertRaisesRegex(DownloadError, "free", self.downloads.resume)
        self.assertEqual(self.downloads.status()["state"], "paused")  # Still there.

    def test_a_broken_note_about_a_download_is_ignored(self):
        for text in ("", "[]", json.dumps({"repo": "a/b"})):
            config.DOWNLOAD.write_text(text)
            self.assertIsNone(Downloads().status())
