import threading
import time

from localchat import config
from localchat.model import Cancel, Cancelled
from localchat.tools import Context, ToolError, commands, files

from .support import TestCase


class FilesTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.context = Context(self.folder, Cancel())
        (self.folder / "main.py").write_text("print('hi')\nprint('hi')\n")

    def test_nothing_outside_the_folder_can_be_reached(self):
        (self.home / "secret.txt").write_text("x")
        (self.folder / "link").symlink_to(self.home / "secret.txt")
        for path in ("../secret.txt", str(self.home / "secret.txt"), "link", "~/x"):
            with self.subTest(path), self.assertRaisesRegex(ToolError, "outside"):
                files.read_file(self.context, path)

    def test_secrets_are_off_limits_and_not_found_by_search(self):
        (self.folder / ".env").write_text("TOKEN=print")
        for name in (".env", ".ENV", ".SSH/config", "id_ecdsa"):
            with self.subTest(name), self.assertRaisesRegex(ToolError, "secrets"):
                files.read_file(self.context, name)
        (self.folder / ".SSH").mkdir()
        (self.folder / ".SSH/notes").write_text("TOKEN")
        (self.folder / "plain.txt").write_text("harmless")
        (self.folder / ".env.local").symlink_to(self.folder / "plain.txt")
        with self.assertRaisesRegex(ToolError, "secrets"):
            files.read_file(self.context, ".env.local")
        self.assertNotIn(".env", files.list_files(self.context).run())
        self.assertNotIn("TOKEN", files.search_files(self.context, "token").run())

    def test_an_edit_shows_a_diff_first_and_keeps_a_backup(self):
        action = files.edit_file(self.context, "main.py", "('hi')\nprint", "()\nprint")
        self.assertTrue(action.needs_approval)
        self.assertIn("\n+print()", action.detail)
        self.assertIn("\n-print('hi')", action.detail)
        self.assertIn("('hi')\nprint", (self.folder / "main.py").read_text())
        action.run()
        self.assertTrue((self.folder / "main.py").read_text().startswith("print()\n"))
        backup = next(config.BACKUPS.iterdir())
        self.assertEqual(backup.read_text(), "print('hi')\nprint('hi')\n")

    def test_an_ambiguous_or_missing_passage_is_refused(self):
        for old, problem in (("print", "appears 2 times"), ("nope", "not found")):
            with self.assertRaisesRegex(ToolError, problem):
                files.edit_file(self.context, "main.py", old, "x")

    def test_your_own_changes_are_never_overwritten(self):
        action = files.write_file(self.context, "main.py", "new")
        (self.folder / "main.py").write_text("changed by you")
        self.assertRaisesRegex(ToolError, "changed in the meantime", action.run)

    def test_long_files_say_what_is_missing(self):
        (self.folder / "long.txt").write_text("\n".join(map(str, range(1000))))
        text = files.read_file(self.context, "long.txt", 11, 5).run()
        self.assertTrue(text.startswith("11\t10\n"))
        self.assertIn("[Lines 16–1000 not shown]", text)


class CommandsTest(TestCase):
    def run_command(self, command: str, seconds: int = 10, cancel=None) -> str:
        self.output = []
        cancel = Cancel() if cancel is None else cancel  # An unset one is falsy.
        context = Context(self.folder, cancel, self.output.append)
        action = commands.run_command(context, command, seconds)
        self.assertTrue(action.needs_approval)
        return action.run()

    def test_output_is_shown_live_and_returned(self):
        self.assertEqual(self.run_command("pwd; echo two"), f"{self.folder}\ntwo")
        self.assertIn("two", "".join(self.output))

    def test_a_needless_cd_is_left_out(self):
        context = Context(self.folder, Cancel())
        action = commands.run_command(context, f"cd {self.folder} && ls -a")
        self.assertEqual((action.title, action.detail), ("Run ls -a", "ls -a"))

    def test_failures_and_timeouts_are_reported(self):
        with self.assertRaisesRegex(ToolError, r"oops\n\n\[Exit code 3\]"):
            self.run_command("echo oops; exit 3")
        with self.assertRaisesRegex(ToolError, "longer than 1 seconds"):
            self.run_command("sleep 30", seconds=1)
        with self.assertRaisesRegex(ToolError, "longer than 1 seconds"):
            self.run_command("sleep 30 > log 2>&1", seconds=1)  # Nothing to read.

    def test_stop_ends_the_command_and_everything_it_started(self):
        cancel, started = Cancel(), time.monotonic()
        marker = self.folder / "late"
        threading.Timer(0.3, cancel.set).start()
        with self.assertRaises(Cancelled):
            self.run_command(
                f"trap '' TERM; (sleep 1; touch {marker}) & sleep 30", 60, cancel
            )
        self.assertLess(time.monotonic() - started, 5)
        time.sleep(1)
        self.assertFalse(marker.exists())
