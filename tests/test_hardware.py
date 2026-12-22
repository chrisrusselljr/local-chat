from unittest.mock import patch

from localchat import config, hardware
from localchat.downloads import DownloadError, Downloads
from localchat.hardware import Check

from .support import TestCase

M1_MAX = "Available devices:\n  MTL0: Apple M1 Max (53084 MiB, 53083 MiB free)\n"


class CheckTest(TestCase):
    def look(self, said: str, binary: str | None = "/llama-server") -> Check:
        check = Check()
        with (
            patch.object(hardware, "find_server", return_value=binary),
            patch.object(hardware, "_run", return_value=said),
        ):
            check.problem(wait=True)  # Asking starts it.
        return check

    def test_a_mac_that_can_run_models(self):
        check = self.look(M1_MAX)
        self.assertEqual(check.problem(), "")
        self.assertEqual(check.graphics_memory(), 53084 * 2**20)

    def test_problems_are_named_and_stop_a_download(self):
        for said, binary, words in (
            ("", None, "missing"),
            ("", "/llama-server", "did not let"),
            ("Available devices:\n  BLAS: Accelerate (0 MiB)", "/x", "virtual machine"),
        ):
            check = self.look(said, binary)
            self.assertIn(words, check.problem())
            with patch.object(hardware, "check", check):
                self.assertRaisesRegex(DownloadError, words, Downloads().start, None)

    def test_nothing_is_said_before_it_is_known(self):
        self.assertEqual(Check().problem(), "")

    def test_the_chips_own_limit_decides(self):
        check = self.look("MTL0: Apple M9 (12124 MiB, 12123 MiB free)")
        with (
            patch.object(hardware, "check", check),
            patch.object(config, "MEMORY_GB", 16),
        ):
            self.assertTrue(hardware.fits(10.5e9))
            self.assertFalse(hardware.fits(11e9))

    def test_the_newest_server_is_used(self):
        said = {
            "/own": "version: 1.2.0 (build 13368, commit 7)",
            "/brew": "version: 900 (x)",
        }
        with (
            patch.object(hardware, "BUNDLED_SERVER", "/own"),
            patch.object(hardware.shutil, "which", return_value="/brew"),
            patch.object(hardware.os.path, "exists", return_value=True),
            patch.object(hardware, "_run", side_effect=lambda path, _: said[path]),
        ):
            self.assertEqual(hardware.find_server(), "/own")
            said["/brew"] = "version: 1.4.0 (build 14000, commit 8)"
            self.assertEqual(hardware.find_server(), "/brew")
